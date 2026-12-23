import { useState } from "react";
import AutomationPanel from "./AutomationPanel";
import CalendarPanel from "./CalendarPanel";
import ContractPanel from "./ContractPanel";
import MetersPanel from "./MetersPanel";
import RulesPanel from "./RulesPanel";

export default function SettingsPage({ canEdit, onChanged, onGuide }: { canEdit: boolean; onChanged: () => void; onGuide?: () => void }) {
  const [version, setVersion] = useState(0); // the other panels show names and ratings too
  const changed = () => {
    setVersion((v) => v + 1);
    onChanged();
  };
  return (
    <main className="scroll-thin min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      {!canEdit && <p className="text-sm text-slate-600 dark:text-slate-300">只有管理員可以修改這一頁的設定。</p>}
      {onGuide && <button className="btn btn-ghost" onClick={onGuide}>打開設定引導</button>}
      <MetersPanel canEdit={canEdit} onChanged={changed} />
      <RulesPanel key={version} canEdit={canEdit} onChanged={onChanged} />
      <ContractPanel key={`contracts-${version}`} canEdit={canEdit} onChanged={onChanged} />
      <CalendarPanel canEdit={canEdit} onChanged={onChanged} />
      <AutomationPanel canEdit={canEdit} />
    </main>
  );
}
