import type { z } from "zod";

import { apiEnvelopeSchema } from "@/types/api";

import { ApiError, CLIENT_ERROR_CODES, NO_HTTP_STATUS } from "./apiError";

/** 所有 API 呼叫都走同源的 proxy，因此只接受這個前綴的相對路徑。 */
const API_PREFIX = "/api/v1/";

type FetchLike = (input: string, init: RequestInit) => Promise<Response>;

export interface ApiRequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  /** 會以 JSON 送出。 */
  body?: unknown;
  signal?: AbortSignal;
  /** 測試時用來替換全域的 fetch。 */
  fetchImpl?: FetchLike;
}

function assertApiPath(path: string): void {
  if (!path.startsWith(API_PREFIX)) {
    throw new Error(`API 路徑必須是以 ${API_PREFIX} 開頭的相對路徑，收到：${path}`);
  }
}

function buildRequestInit({ method = "GET", body, signal }: ApiRequestOptions): RequestInit {
  const hasBody = body !== undefined;
  return {
    method,
    headers: hasBody
      ? { Accept: "application/json", "Content-Type": "application/json" }
      : { Accept: "application/json" },
    body: hasBody ? JSON.stringify(body) : undefined,
    cache: "no-store",
    signal,
  };
}

async function sendRequest(path: string, options: ApiRequestOptions): Promise<Response> {
  const fetchImpl = options.fetchImpl ?? fetch;
  try {
    return await fetchImpl(path, buildRequestInit(options));
  } catch (error) {
    // 呼叫端主動取消（例如元件卸載）不是錯誤，原樣往外丟。
    if (options.signal?.aborted) {
      throw error;
    }
    throw new ApiError({
      code: CLIENT_ERROR_CODES.NETWORK_ERROR,
      message: "無法連線到前端伺服器，請確認網路連線。",
      status: NO_HTTP_STATUS,
      cause: error,
    });
  }
}

function invalidResponse(message: string, status: number, details?: unknown): ApiError {
  return new ApiError({ code: CLIENT_ERROR_CODES.INVALID_RESPONSE, message, status, details });
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch (error) {
    throw new ApiError({
      code: CLIENT_ERROR_CODES.INVALID_RESPONSE,
      message: "伺服器回應不是合法的 JSON。",
      status: response.status,
      cause: error,
    });
  }
}

/** 成功的 envelope 裡還沒有驗證過的內容。 */
interface SuccessEnvelope {
  data: unknown;
  meta: unknown;
  status: number;
}

/** 解析回應裡的 envelope；envelope 表示失敗時丟出後端提供的錯誤。 */
async function readEnvelope(response: Response): Promise<SuccessEnvelope> {
  const envelope = apiEnvelopeSchema.safeParse(await readJson(response));
  if (!envelope.success) {
    throw invalidResponse("伺服器回應不符合 API envelope 格式。", response.status);
  }

  const { success, data, error, meta } = envelope.data;
  if (!success) {
    throw new ApiError({
      code: error?.code ?? CLIENT_ERROR_CODES.UNKNOWN_ERROR,
      message: error?.message ?? "伺服器回報失敗，但沒有提供錯誤內容。",
      status: response.status,
      details: error?.details,
    });
  }
  return { data, meta, status: response.status };
}

/** 送出請求並解析 envelope；envelope 表示失敗時丟出後端提供的錯誤。 */
async function requestEnvelope(path: string, options: ApiRequestOptions): Promise<SuccessEnvelope> {
  assertApiPath(path);
  return readEnvelope(await sendRequest(path, options));
}

function parseContent<T>(schema: z.ZodType<T>, content: unknown, status: number, message: string): T {
  const parsed = schema.safeParse(content);
  if (!parsed.success) {
    throw invalidResponse(message, status, parsed.error.issues);
  }
  return parsed.data;
}

/**
 * 呼叫後端 API 並回傳 envelope 內通過 schema 驗證的 `data`。
 *
 * 成功與否以 envelope 的 `success` 為準，而不是 HTTP 狀態碼：
 * health 在整體狀態為 down 時會回 503，但 body 仍然是帶有資料的成功 envelope。
 *
 * @throws {ApiError} 連線失敗、回應格式不符，或 envelope 表示失敗時
 */
export async function apiRequest<T>(
  path: string,
  dataSchema: z.ZodType<T>,
  options: ApiRequestOptions = {},
): Promise<T> {
  const { data, status } = await requestEnvelope(path, options);
  return parseContent(dataSchema, data, status, "伺服器回應的資料不符合預期的格式。");
}

/** `data` 與 `meta` 都通過驗證的回應。 */
export interface ApiResult<T, M> {
  data: T;
  meta: M;
}

/**
 * 與 `apiRequest` 相同，另外回傳通過 schema 驗證的 `meta`
 * （例如分析結果是哪一次分析算出來的）。
 *
 * @throws {ApiError} 連線失敗、回應格式不符，或 envelope 表示失敗時
 */
export async function apiRequestWithMeta<T, M>(
  path: string,
  dataSchema: z.ZodType<T>,
  metaSchema: z.ZodType<M>,
  options: ApiRequestOptions = {},
): Promise<ApiResult<T, M>> {
  const envelope = await requestEnvelope(path, options);
  const { status } = envelope;
  return {
    data: parseContent(dataSchema, envelope.data, status, "伺服器回應的資料不符合預期的格式。"),
    meta: parseContent(metaSchema, envelope.meta, status, "伺服器回應的 meta 不符合預期的格式。"),
  };
}

/** 後端回傳的檔案：內容，以及後端在 `Content-Disposition` 指定的檔名（沒有指定時是 `null`）。 */
export interface ApiFile {
  blob: Blob;
  filename: string | null;
}

const FILENAME_PATTERN = /filename="([^"]+)"/;

function readFilename(response: Response): string | null {
  const disposition = response.headers.get("content-disposition") ?? "";
  return FILENAME_PATTERN.exec(disposition)?.[1] ?? null;
}

/**
 * 下載後端回傳檔案（不是 envelope）的端點。
 *
 * 成功時回應是檔案本身；失敗時後端回的仍然是 envelope，這裡把它轉成錯誤丟出，
 * 不會把錯誤內容當成檔案交給呼叫端。
 *
 * @throws {ApiError} 連線失敗、後端拒絕，或失敗的回應不是 envelope 時
 */
export async function apiFileRequest(
  path: string,
  options: Pick<ApiRequestOptions, "signal" | "fetchImpl"> = {},
): Promise<ApiFile> {
  assertApiPath(path);
  const response = await sendRequest(path, options);
  if (!response.ok) {
    await readEnvelope(response);
    // 失敗的狀態碼卻帶著成功的 envelope：不是檔案，也不知道失敗的原因。
    throw invalidResponse("伺服器回報失敗，但沒有提供錯誤內容。", response.status);
  }
  return { blob: await response.blob(), filename: readFilename(response) };
}
