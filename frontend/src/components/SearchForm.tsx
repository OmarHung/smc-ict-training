"use client";

import { useState, type FormEvent } from "react";

import { Button } from "./Button";
import { TextField } from "./TextField";

/** 後端檢索的長度限制（知識庫與交易記憶相同）。 */
const MIN_QUERY_LENGTH = 2;
const MAX_QUERY_LENGTH = 300;

type SearchFormProps = {
  label: string;
  hint: string;
  isSearching: boolean;
  onSearch: (query: string) => void;
};

/** 檢索框：按下按鈕或 Enter 才查詢，不會每打一個字就查一次。 */
export function SearchForm({ label, hint, isSearching, onSearch }: SearchFormProps) {
  const [text, setText] = useState("");
  const [error, setError] = useState<string>();

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const query = text.trim();
    const isValid = query.length >= MIN_QUERY_LENGTH && query.length <= MAX_QUERY_LENGTH;
    setError(isValid ? undefined : `請輸入 ${MIN_QUERY_LENGTH} 到 ${MAX_QUERY_LENGTH} 個字。`);
    if (isValid) {
      onSearch(query);
    }
  };

  return (
    <form
      className="flex flex-col items-start gap-4 px-card pb-card"
      noValidate
      onSubmit={submit}
      role="search"
    >
      <div className="w-full">
        <TextField error={error} hint={hint} label={label} onChange={setText} value={text} />
      </div>
      <Button disabled={isSearching} type="submit">
        {isSearching ? "檢索中…" : "檢索"}
      </Button>
    </form>
  );
}
