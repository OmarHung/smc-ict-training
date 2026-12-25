"use client";

import { useRef } from "react";

import { CloseIcon, MenuIcon } from "./icons";
import { SidebarContent } from "./SidebarContent";

const ICON_BUTTON_CLASSES =
  "flex size-11 flex-none cursor-pointer items-center justify-center text-secondary transition-colors hover:text-ink";

/**
 * 手機與平板的導覽：側邊欄收進一個全螢幕的選單。
 * 使用原生的 <dialog>，焦點鎖定與 Esc 關閉都由瀏覽器處理。
 */
export function MobileNav() {
  const dialogRef = useRef<HTMLDialogElement>(null);

  const handleOpen = () => dialogRef.current?.showModal();
  const handleClose = () => dialogRef.current?.close();

  return (
    <>
      <button
        aria-label="開啟導覽選單"
        className={ICON_BUTTON_CLASSES}
        onClick={handleOpen}
        type="button"
      >
        <MenuIcon />
      </button>
      <dialog
        aria-label="導覽選單"
        className="m-0 h-dvh max-h-none w-full max-w-none overflow-y-auto bg-ground text-ink"
        ref={dialogRef}
      >
        <button
          aria-label="關閉導覽選單"
          className={`${ICON_BUTTON_CLASSES} absolute top-2.5 right-1`}
          onClick={handleClose}
          type="button"
        >
          <CloseIcon />
        </button>
        <SidebarContent onNavigate={handleClose} />
      </dialog>
    </>
  );
}
