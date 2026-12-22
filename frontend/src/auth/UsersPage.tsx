import { useCallback, useEffect, useState } from "react";
import { authApi } from "../api";
import type { Role, SecurityEvent, User } from "../types";
import { EVENT_LABEL, MIN_PASSWORD, ROLES } from "./labels";

/** Readable one-time password; the owner has to replace it at first login. */
function temporaryPassword(): string {
  const alphabet = "abcdefghjkmnpqrstuvwxyz23456789"; // 31 characters, no look-alikes
  let out = "";
  while (out.length < 14) {
    const b = crypto.getRandomValues(new Uint8Array(1))[0];
    if (b < 248) out += alphabet[b % 31]; // 248 = 8 * 31, avoids modulo bias
  }
  return out;
}

export default function UsersPage({ me }: { me: User }) {
  const [users, setUsers] = useState<User[]>([]);
  const [events, setEvents] = useState<SecurityEvent[]>([]);
  const [username, setUsername] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [role, setRole] = useState<Role>("operator");
  const [issued, setIssued] = useState<{ username: string; password: string } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    const [u, e] = await Promise.all([authApi.users(), authApi.securityLog()]);
    setUsers(u);
    setEvents(e);
  }, []);
  useEffect(() => {
    load().catch((e) => setError((e as Error).message));
  }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    setIssued(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const create = (e: React.FormEvent) => {
    e.preventDefault();
    act(async () => {
      const password = temporaryPassword();
      const u = await authApi.createUser({ username, display_name: displayName, role, password });
      setIssued({ username: u.username, password });
      setUsername("");
      setDisplayName("");
    });
  };

  const reset = (u: User) => {
    if (!window.confirm(`重設「${u.display_name}」的密碼？對方會立刻被登出。`)) return;
    act(async () => {
      const password = temporaryPassword();
      await authApi.resetPassword(u.username, password);
      setIssued({ username: u.username, password });
    });
  };

  const toggle = (u: User) => {
    if (u.active && !window.confirm(`停用「${u.display_name}」？對方會立刻被登出，稽核紀錄會保留。`)) return;
    act(() => authApi.updateUser(u.username, { active: !u.active }));
  };

  return (
    <main className="scroll-thin min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      {error && <p role="alert" className="rounded-lg border border-red-200 bg-red-50 px-4 py-2.5 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">⚠ {error}</p>}
      {issued && (
        <div role="status" className="panel px-4 py-3 text-sm">
          <b>{issued.username}</b> 的一次性密碼：<code className="select-all rounded bg-slate-100 px-2 py-1 font-mono text-base dark:bg-slate-800">{issued.password}</code>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">只會顯示這一次。請交給本人，對方第一次登入時必須換成自己的密碼（至少 {MIN_PASSWORD} 個字元）。</p>
        </div>
      )}

      <form className="panel flex flex-wrap items-end gap-3 p-4" onSubmit={create}>
        <div>
          <label className="label" htmlFor="new-user">帳號</label>
          <input id="new-user" className="field" required minLength={2} maxLength={64} autoCapitalize="none" autoComplete="off" value={username} onChange={(e) => setUsername(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="new-name">顯示名稱</label>
          <input id="new-name" className="field" maxLength={128} autoComplete="off" value={displayName} onChange={(e) => setDisplayName(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="new-role">角色</label>
          <select id="new-role" className="field" value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}：{r.hint}</option>)}
          </select>
        </div>
        <button className="btn btn-primary" disabled={busy}>新增使用者</button>
      </form>

      <section className="panel overflow-x-auto p-4">
        <h2 className="mb-2 text-sm font-semibold">使用者</h2>
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-slate-500 dark:text-slate-400">
            <tr>{["帳號", "顯示名稱", "角色", "狀態", ""].map((h) => <th key={h} className="py-1.5 pr-3 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody>
            {users.map((u) => (
              <tr key={u.username} className={`border-t border-slate-200 dark:border-slate-800 ${u.active ? "" : "text-slate-400"}`}>
                <td className="py-2 pr-3 font-mono text-xs">{u.username}</td>
                <td className="py-2 pr-3">{u.display_name}</td>
                <td className="py-2 pr-3">
                  <select className="field !w-auto !py-1" aria-label={`${u.username} 的角色`} value={u.role} disabled={busy || u.username === me.username}
                    onChange={(e) => { const r = e.target.value as Role; act(() => authApi.updateUser(u.username, { role: r })); }}>
                    {ROLES.map((r) => <option key={r.value} value={r.value}>{r.label}</option>)}
                  </select>
                </td>
                <td className="py-2 pr-3 text-xs">{!u.active ? "已停用" : u.must_change_password ? "等待換密碼" : "使用中"}</td>
                <td className="py-2 text-right">
                  {u.username === me.username ? <span className="text-xs text-slate-500">這是你</span> : (
                    <span className="inline-flex gap-2">
                      {u.active && <button className="btn btn-ghost !text-xs" disabled={busy} onClick={() => reset(u)}>重設密碼</button>}
                      <button className="btn btn-ghost !text-xs" disabled={busy} onClick={() => toggle(u)}>{u.active ? "停用" : "啟用"}</button>
                    </span>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      <section className="panel overflow-x-auto p-4">
        <h2 className="mb-2 text-sm font-semibold">帳號活動（最近 100 筆）</h2>
        <table className="w-full text-xs">
          <tbody>
            {events.map((e) => (
              <tr key={e.log_id} className="border-t border-slate-100 first:border-0 dark:border-slate-800">
                <td className="py-1.5 pr-3 tabular-nums text-slate-500">{new Date(e.created_at).toLocaleString()}</td>
                <td className="py-1.5 pr-3 font-medium">{EVENT_LABEL[e.event] ?? e.event}</td>
                <td className="py-1.5 pr-3 font-mono">{e.username}</td>
                <td className="py-1.5 text-slate-500">{e.actor_id !== e.username && `由 ${e.actor_id}`} {e.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </main>
  );
}
