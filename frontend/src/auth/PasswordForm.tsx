import { useState } from "react";
import { authApi } from "../api";
import type { User } from "../types";
import { MIN_PASSWORD } from "./labels";

export default function PasswordForm({ user, onDone, onCancel }: { user: User; onDone: (u: User) => void; onCancel?: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (next !== again) return setError("兩次輸入的新密碼不一致");
    setBusy(true);
    setError(null);
    try {
      onDone(await authApi.changePassword(current, next));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <form className="space-y-3" onSubmit={submit}>
      <input type="hidden" autoComplete="username" value={user.username} readOnly />
      <div>
        <label className="label" htmlFor="pw-current">目前密碼</label>
        <input id="pw-current" className="field" type="password" autoComplete="current-password" required autoFocus value={current} onChange={(e) => setCurrent(e.target.value)} />
      </div>
      <div>
        <label className="label" htmlFor="pw-new">新密碼（至少 {MIN_PASSWORD} 個字元）</label>
        <input id="pw-new" className="field" type="password" autoComplete="new-password" required minLength={MIN_PASSWORD} value={next} onChange={(e) => setNext(e.target.value)} />
      </div>
      <div>
        <label className="label" htmlFor="pw-again">再輸入一次新密碼</label>
        <input id="pw-again" className="field" type="password" autoComplete="new-password" required value={again} onChange={(e) => setAgain(e.target.value)} />
      </div>
      {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
      <div className="flex justify-end gap-2">
        {onCancel && <button type="button" className="btn btn-ghost" onClick={onCancel}>取消</button>}
        <button className="btn btn-primary" disabled={busy}>{busy ? "更新中…" : "變更密碼"}</button>
      </div>
    </form>
  );
}
