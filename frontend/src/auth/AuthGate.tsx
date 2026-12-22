import { useCallback, useEffect, useState } from "react";
import App from "../App";
import { ApiError, SIGNED_OUT_EVENT, authApi } from "../api";
import type { User } from "../types";
import PasswordForm from "./PasswordForm";

/** Nothing of the app is mounted (or fetched) before somebody is signed in. */
export default function AuthGate() {
  const [user, setUser] = useState<User | null>(null);
  const [state, setState] = useState<"loading" | "ready" | "down">("loading");
  const [notice, setNotice] = useState<string | null>(null);

  const load = useCallback(() => {
    authApi
      .me()
      .then((u) => { setUser(u); setState("ready"); })
      .catch((e) => {
        setUser(null);
        setState(e instanceof ApiError && e.status === 401 ? "ready" : "down");
      });
  }, []);

  useEffect(() => {
    document.documentElement.classList.toggle("dark", localStorage.getItem("ems-vee.theme") === "dark");
    load();
    const expired = () => { setUser(null); setNotice("登入已過期，請重新登入。"); };
    window.addEventListener(SIGNED_OUT_EVENT, expired);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, expired);
  }, [load]);

  const signOut = async () => {
    try {
      await authApi.logout();
      setNotice(null);
      setUser(null);
    } catch {
      window.alert("登出失敗，請確認網路連線後再試一次。");
    }
  };

  if (state === "loading") return null;
  if (state === "down")
    return (
      <Card title="無法連線到後端">
        <p className="text-sm text-slate-600 dark:text-slate-300">請先啟動 backend：<code className="font-mono">uvicorn app.main:app --reload</code></p>
        <button className="btn btn-primary" onClick={load}>重試</button>
      </Card>
    );
  if (!user) return <Login notice={notice} onLogin={(u) => { setNotice(null); setUser(u); }} />;
  if (user.must_change_password)
    return (
      <Card title="請設定自己的密碼">
        <p className="text-sm text-slate-600 dark:text-slate-300">目前的密碼是別人給你的。換成只有你知道的密碼後，稽核紀錄才能確認是你本人操作。</p>
        <PasswordForm user={user} onDone={setUser} />
        <button className="text-xs text-slate-500 hover:underline" onClick={signOut}>登出</button>
      </Card>
    );
  return <App key={user.username} user={user} onSignOut={signOut} />;
}

function Card({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="flex h-full items-center justify-center p-4">
      <div className="panel w-full max-w-sm space-y-4 p-6">
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand text-white" aria-hidden>⚡</span>
          <h1 className="text-lg">{title}</h1>
        </div>
        {children}
      </div>
    </main>
  );
}

function Login({ notice, onLogin }: { notice: string | null; onLogin: (u: User) => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      onLogin(await authApi.login(username, password));
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  };

  return (
    <Card title="EMS 資料品質覆核後台">
      {notice && <p role="status" className="text-sm text-amber-800 dark:text-amber-300">{notice}</p>}
      <form className="space-y-3" onSubmit={submit}>
        <div>
          <label className="label" htmlFor="login-user">帳號</label>
          <input id="login-user" className="field" autoComplete="username" autoCapitalize="none" required autoFocus value={username} onChange={(e) => setUsername(e.target.value)} />
        </div>
        <div>
          <label className="label" htmlFor="login-pw">密碼</label>
          <input id="login-pw" className="field" type="password" autoComplete="current-password" required value={password} onChange={(e) => setPassword(e.target.value)} />
        </div>
        {error && <p role="alert" className="text-sm text-red-700 dark:text-red-300">⚠ {error}</p>}
        <button className="btn btn-primary w-full justify-center" disabled={busy}>{busy ? "登入中…" : "登入"}</button>
      </form>
    </Card>
  );
}
