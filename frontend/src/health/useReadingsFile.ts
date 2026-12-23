import { useRef, useState } from "react";
import { readText } from "../readText";
import { hcApi } from "./api";
import type { ColumnMapping, Inspection } from "./types";

/** A chosen readings file: its text, and what its columns are. */
export function useReadingsFile(onChange: () => void) {
  const [file, setFile] = useState<File | null>(null);
  const [text, setText] = useState("");
  const [found, setFound] = useState<Inspection | null>(null);
  const [mapping, setMappingState] = useState<ColumnMapping | null>(null);
  const [open, setOpen] = useState(false);
  const [reading, setReading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const latest = useRef(0);

  const choose = async (f: File | null) => {
    const turn = ++latest.current; // another file may be chosen while this one is read
    setFile(f);
    setFound(null);
    setMappingState(null);
    setOpen(false);
    setError(null);
    setReading(!!f);
    onChange();
    if (!f) return;
    try {
      const content = await readText(f);
      const r = await hcApi.inspect(content);
      if (turn !== latest.current) return;
      setText(content);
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

  return { file, text, found, mapping, setMapping, open, setOpen, reading, error, choose };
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
