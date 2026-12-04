import { ChevronDown, Info } from "lucide-react";
import { useState } from "react";
import type { Notice } from "../api/types";

/** The quiet line that holds whatever caveats the data has, so they never take over the top of a page. */
export function DataNotes({ notices }: { notices?: Notice[] }) {
  const [open, setOpen] = useState(false);
  const n = notices?.length ?? 0;
  if (!n) return null;
  return (
    <div className="brief-notes">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        <Info aria-hidden="true" />
        {n === 1 ? "1 note about this data" : `${n} notes about this data`}
        <ChevronDown aria-hidden="true" className={open ? "up" : ""} />
      </button>
      {open && (
        <ul>
          {notices!.map((x, i) => (
            <li key={i}>{x.text}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
