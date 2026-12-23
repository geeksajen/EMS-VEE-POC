import type { Role } from "../types";

export const MIN_PASSWORD = 10;

export const ROLES: { value: Role; label: string; hint: string }[] = [
  { value: "viewer", label: "檢視", hint: "只能看資料、異常與稽核紀錄" },
  { value: "operator", label: "操作", hint: "可以體檢、匯入、推估與編輯" },
  { value: "admin", label: "管理員", hint: "另外可以管理使用者、刪除體檢、重置資料" },
];

export const roleLabel = (r: Role) => ROLES.find((x) => x.value === r)?.label ?? r;

export const EVENT_LABEL: Record<string, string> = {
  LOGIN: "登入",
  LOGIN_FAILED: "登入失敗",
  PASSWORD_CHANGED: "變更密碼",
  PASSWORD_RESET: "重設密碼",
  USER_CREATED: "新增帳號",
  USER_ACTIVATED: "啟用帳號",
  USER_DEACTIVATED: "停用帳號",
  ROLE_CHANGED: "變更角色",
  DATA_RESET: "重置資料",
  RULES_CHANGED: "變更電錶規則",
  METERS_CHANGED: "修改電錶資料",
  CALENDAR_CHANGED: "變更行事曆",
  CONTRACT_CHANGED: "變更台電契約",
  AUTOMATION_CHANGED: "變更自動匯入與通知",
  MONTH_SUBMITTED: "月結送審",
  MONTH_LOCKED: "月結核准",
  MONTH_REJECTED: "月結退回",
  MONTH_WITHDRAWN: "月結撤回",
  MONTH_REOPENED: "月結解鎖",
};
