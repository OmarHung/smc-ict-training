type NoteListProps = {
  label: string;
  notes: readonly string[];
};

/** 後端附上的說明，原樣列出；沒有就不佔位置。 */
export function NoteList({ label, notes }: NoteListProps) {
  if (notes.length === 0) {
    return null;
  }
  return (
    <ul
      aria-label={label}
      className="flex list-disc flex-col gap-1 pl-5 text-small break-words text-muted"
    >
      {notes.map((note) => (
        <li key={note}>{note}</li>
      ))}
    </ul>
  );
}
