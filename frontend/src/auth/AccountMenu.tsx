import { useState } from "react";
import type { User } from "../types";
import PasswordForm from "./PasswordForm";
import { roleLabel } from "./labels";

export default function AccountMenu({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const [open, setOpen] = useState(false);
  const [changing, setChanging] = useState(false);
  const [done, setDone] = useState(false);
  const close = () => { setOpen(false); setChanging(false); setDone(false); };

  return (
    <div className="relative" onKeyDown={(e) => e.key === "Escape" && close()}>
      <button className="btn btn-ghost" aria-expanded={open} onClick={() => (open ? close() : setOpen(true))}>
        {user.display_name} <span className="text-xs font-normal text-slate-500">{roleLabel(user.role)}</span>
      </button>
      {open && (
        <>
          <div className="fixed inset-0 z-30" onClick={close} />
          <div className="panel absolute right-0 z-40 mt-2 w-72 space-y-3 p-4 shadow-lg">
            <div className="text-xs text-slate-500">以 <span className="font-mono">{user.username}</span> 登入</div>
            {changing ? (
              <PasswordForm user={user} onDone={() => { setChanging(false); setDone(true); }} onCancel={() => setChanging(false)} />
            ) : (
              <>
                {done && <p role="status" className="text-sm">✓ 密碼已變更，其他裝置已登出。</p>}
                <div className="flex gap-2">
                  <button className="btn btn-ghost" onClick={() => { setDone(false); setChanging(true); }}>變更密碼</button>
                  <button className="btn btn-ghost" onClick={onSignOut}>登出</button>
                </div>
              </>
            )}
          </div>
        </>
      )}
    </div>
  );
}
