import CalendarPanel from "./CalendarPanel";
import ContractPanel from "./ContractPanel";
import RulesPanel from "./RulesPanel";

export default function SettingsPage({ canEdit, onChanged }: { canEdit: boolean; onChanged: () => void }) {
  return (
    <main className="scroll-thin min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
      {!canEdit && <p className="text-sm text-slate-600 dark:text-slate-300">只有管理員可以修改這一頁的設定。</p>}
      <RulesPanel canEdit={canEdit} onChanged={onChanged} />
      <ContractPanel canEdit={canEdit} />
      <CalendarPanel canEdit={canEdit} />
    </main>
  );
}
