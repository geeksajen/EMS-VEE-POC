import { useRef, useState } from "react";
import { hcApi } from "./api";
import { readTable, type Table } from "./readTable";
import type { ColumnMapping, Inspection } from "./types";

/** A chosen readings file: its text, and what its columns are. */
export function useReadingsFile(onChange: () => void) {
  const [file, setFile] = useState<File | null>(null);
  const [table, setTable] = useState<Table | null>(null);
  const [found, setFound] = useState<Inspection | null>(null);
  const [mapping, setMappingState] = useState<ColumnMapping | null>(null);
  const [open, setOpen] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  const choose = async (f: File | null, sheet?: string) => {
    const turn = ++latest.current; // another file may be chosen while this one is read
    setFile(f);
    // while another sheet is read, the list of sheets stays
    setTable((t) => (sheet && t ? { ...t, sheet } : null));
    setFound(null);
    setMappingState(null);
    setOpen(false);
    setError(null);
    setReading(!!f);
    onChange();
    if (!f) return;
    try {
      const read = await readTable(f, sheet);
      if (turn !== latest.current) return;
      setTable(read);
      const r = await hcApi.inspect(read.text);
      if (turn !== latest.current) return;
      setFound(r);
      setMappingState(r.mapping);
      setOpen(!r.ready);
    } catch (e) {
      if (turn === latest.current) setError((e as Error).message);
    } finally {
      if (turn === latest.current) setReading(false);
    }
  };

  const setMapping = (m: ColumnMapping) => {
    setMappingState(m);
    onChange();
  };

  const text = table?.text ?? "";
  const sheets = table?.sheets ?? [];
  const sheet = table?.sheet ?? null;
  const name = file ? file.name + (sheets.length > 1 ? `（${sheet}）` : "") : "";
  return { file, name, text, sheets, sheet, found, mapping, setMapping, open, setOpen, reading, error, choose };
}

/** How many answers the mapping still needs. */
export function openQuestions(m: ColumnMapping): number {
  const uses = m.columns.map((c) => c.use);
  const named = uses.includes("meter");
  return (
    uses.filter((u) => u === "").length +
    (uses.includes("time") ? 0 : 1) +
    (m.date_order ? 0 : 1) +
    (uses.includes("metric") ? Object.values(m.metrics).filter((k) => k === "").length : 0) +
    (named ? 0 : m.columns.filter((c) => isValue(c.use) && !c.meter_id.trim()).length)
  );
}

export const isValue = (use: string) => ["value", "kwh_total", "kwh_interval", "kw"].includes(use);
