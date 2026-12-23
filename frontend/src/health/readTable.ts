import { readText } from "../readText";
import { hcApi } from "./api";

export interface Table {
  /** CSV text, also for an Excel file */
  text: string;
  /** the worksheets of an Excel file, and the one that was read */
  sheets: string[];
  sheet: string | null;
}

export const TABLE_FILES = ".csv,text/csv,.xlsx,.xls";

/** Reads a CSV or Excel file. The content decides, not the name: many systems save text as .xls. */
export async function readTable(file: File, sheet?: string): Promise<Table> {
  const head = new Uint8Array(await file.slice(0, 4).arrayBuffer());
  const starts = (...bytes: number[]) => bytes.every((b, i) => head[i] === b);
  const isExcel = starts(0x50, 0x4b, 0x03, 0x04) || starts(0xd0, 0xcf, 0x11, 0xe0);
  if (!isExcel) return { text: await readText(file), sheets: [], sheet: null };
  const r = await hcApi.excel(file, sheet);
  return { text: r.csv, sheets: r.sheets, sheet: r.sheet };
}
