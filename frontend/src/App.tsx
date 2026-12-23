import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api } from "./api";
import AccountMenu from "./auth/AccountMenu";
import ReportPage from "./report/ReportPage";
import SettingsPage from "./settings/SettingsPage";
import SetupPage from "./setup/SetupPage";
import UsersPage from "./auth/UsersPage";
import AuditDrawer from "./components/AuditDrawer";
import { BalancePanel, BalanceQueue } from "./components/BalanceReview";
import ConflictsPage from "./components/ConflictsPage";
import EditDialog from "./components/EditDialog";
import EditToolbar from "./components/EditToolbar";
import ExceptionQueue, { type QueueFilters } from "./components/ExceptionQueue";
import KpiBar from "./components/KpiBar";
import TimeSeriesChart, { type Layers } from "./components/TimeSeriesChart";
import HealthCheckPage from "./health/HealthCheckPage";
import { ACTION_LABEL, METRIC_LABEL, STATUS_COLORS, STATUS_ICON } from "./theme";
import type {
  BalanceGroup,
  EditAction,
  EditRequest,
  ExceptionEvent,
  FocusRequest,
  Kpi,
  Meta,
  Meter,
  MetricType,
  Selection,
  SetupStatus,
  TelemetrySeries,
  User,
  Workspace,
} from "./types";

const DAY = 24 * 3600 * 1000;

type Toast = { kind: "ok" | "err"; text: string } | null;

type View = "setup" | "review" | "conflicts" | "health" | "report" | "settings" | "users";

export default function App({ user, onSignOut }: { user: User; onSignOut: () => void }) {
  const canWrite = user.role !== "viewer";
  const isAdmin = user.role === "admin";
  const [dark, setDark] = useState(() => localStorage.getItem("ems-vee.theme") === "dark");
  const [firstVisit] = useState(() => localStorage.getItem("ems-vee.view") === null);
  const [setup, setSetup] = useState<SetupStatus | null>(null);
  const [view, setView] = useState<View>(() =>
    localStorage.getItem("ems-vee.view") === "health" ? "health" : "review",
  );
  useEffect(() => localStorage.setItem("ems-vee.view", view), [view]);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [meters, setMeters] = useState<Meter[]>([]);
  const [meterId, setMeterId] = useState<string>("");
  const [metric, setMetric] = useState<MetricType>("kW_demand");
  const [series, setSeries] = useState<TelemetrySeries | null>(null);
  const [kpi, setKpi] = useState<Kpi | null>(null);
  const [kpiScope, setKpiScope] = useState<"all" | "meter">("all");
  const [events, setEvents] = useState<ExceptionEvent[]>([]);
  const [filters, setFilters] = useState<QueueFilters>({
    meter_id: "",
    metric_type: "",
    anomaly: "",
    statuses: ["FAILED_UNRESOLVED", "ESTIMATED"],
  });
  const [activeEvent, setActiveEvent] = useState<string | null>(null);
  const [selection, setSelection] = useState<Selection | null>(null);
  const [focus, setFocus] = useState<FocusRequest | null>(null);
  const [brushMode, setBrushMode] = useState(false);
  const [layers, setLayers] = useState<Layers>({ raw: true, effective: true, unresolved: true, limit: true });
  const [dialog, setDialog] = useState<EditAction | null>(null);
  const [auditOpen, setAuditOpen] = useState(false);
  const [queue, setQueue] = useState<"points" | "balance">("points");
  const [groups, setGroups] = useState<BalanceGroup[] | null>(null);
  const [balanceEvent, setBalanceEvent] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [busy, setBusy] = useState<string | null>(null);
  const [toast, setToast] = useState<Toast>(null);
  const [backendDown, setBackendDown] = useState(false);

  const refresh = () => setRefreshKey((k) => k + 1);
  const notify = (kind: "ok" | "err", text: string) => setToast({ kind, text });

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("ems-vee.theme", dark ? "dark" : "light");
  }, [dark]);

  useEffect(() => {
    if (!toast) return;
    const id = setTimeout(() => setToast(null), toast.kind === "err" ? 7000 : 4000);
    return () => clearTimeout(id);
  }, [toast]);

  useEffect(() => {
    if (canWrite) api.setup().then(setSetup).catch(() => undefined);
  }, [canWrite, refreshKey]);
  // someone new to an installation that is not set up yet starts with the guide
  const guided = useRef(false);
  useEffect(() => {
    if (!setup || guided.current) return;
    guided.current = true;
    if (firstVisit && setup.remaining > 0) setView("setup");
  }, [setup, firstVisit]);

  // bootstrap
  useEffect(() => {
    Promise.all([api.meta(), api.meters(), api.workspace()])
      .then(([m, ms, ws]) => {
        setMeta(m);
        setMeters(ms);
        setWorkspace(ws);
        setMeterId((cur) => (ms.some((x) => x.meter_id === cur) ? cur : ms[0]?.meter_id ?? ""));
        setBackendDown(false);
      })
      .catch(() => setBackendDown(true));
  }, [refreshKey]);

  useEffect(() => {
    // after an import or a reset the old meter may be gone until bootstrap picks a new one
    if (!meters.some((m) => m.meter_id === meterId)) return;
    api.telemetry(meterId, metric).then(setSeries).catch((e) => notify("err", e.message));
  }, [meters, meterId, metric]);

  useEffect(() => {
    if (kpiScope === "meter" && !meters.some((m) => m.meter_id === meterId)) return;
    api.kpi(kpiScope === "meter" ? meterId : undefined).then(setKpi).catch(() => undefined);
  }, [kpiScope, meters, meterId]);

  useEffect(() => {
    if (view === "review") api.balance().then(setGroups).catch(() => undefined);
  }, [view, refreshKey]);

  useEffect(() => {
    if (filters.statuses.length === 0) {
      setEvents([]);
      return;
    }
    api
      .exceptions({
        meter_id: filters.meter_id || undefined,
        metric_type: filters.metric_type || undefined,
        anomaly: filters.anomaly || undefined,
        status: filters.statuses,
      })
      .then(setEvents)
      .catch(() => undefined);
  }, [filters, refreshKey]);

  const meter = useMemo(() => meters.find((m) => m.meter_id === meterId) ?? null, [meters, meterId]);
  const seriesMatches = series && series.meter.meter_id === meterId && series.metric_type === metric;

  const selectedPoints = useMemo(() => {
    if (!selection || !seriesMatches) return [];
    const a = new Date(selection.start).getTime();
    const b = new Date(selection.end).getTime();
    return series!.points.filter((p) => {
      const t = new Date(p.time).getTime();
      return t >= a && t <= b;
    });
  }, [selection, series, seriesMatches]);

  const changeSeries = (m: string, mt: MetricType) => {
    setMeterId(m);
    setMetric(mt);
    setSelection(null);
    setActiveEvent(null);
  };

  const focusOn = useCallback((m: string, mt: MetricType, start: string, end: string) => {
    setMeterId(m);
    setMetric(mt);
    setSelection({ start, end });
    setFocus({ start: new Date(start).getTime() - DAY, end: new Date(end).getTime() + DAY, key: Date.now() });
  }, []);

  const pickEvent = (e: ExceptionEvent) => {
    setActiveEvent(e.event_id);
    focusOn(e.meter_id, e.metric_type, e.start_time, e.end_time);
  };

  const run = async (label: string, fn: () => Promise<string>) => {
    setBusy(label);
    try {
      notify("ok", await fn());
      refresh();
    } catch (e) {
      notify("err", `${label}失敗：${(e as Error).message}`);
    } finally {
      setBusy(null);
    }
  };

  const submitEdit = async (req: EditRequest) => {
    const res = await api.edit(req);
    setDialog(null);
    const skipped = res.skipped.length ? `，略過 ${res.skipped.length} 筆（${[...new Set(res.skipped.map((s) => s.reason))].join("、")}）` : "";
    notify("ok", `${ACTION_LABEL[res.action]}：已更新 ${res.updated} / ${res.selected} 筆${skipped}`);
    refresh();
  };

  const reasonLabels = Object.fromEntries([...(meta?.reason_codes ?? []), ...(meta?.system_reason_codes ?? [])].map((r) => [r.code, r.label]));
  const resetWarning = workspace?.demo
    ? "將清空所有資料（含稽核紀錄）並重新產生 Mock 資料、執行驗證。確定？"
    : `目前是匯入的資料（共匯入 ${workspace?.imports.length ?? 0} 次），不是 Mock 資料。\n\n重置會永久刪除匯入的原始資料、人工編輯與稽核紀錄，無法復原。確定要刪除？`;

  const openBalance = groups?.reduce((n, g) => n + g.events.filter((e) => e.status === "OPEN").length, 0) ?? 0;
  const queueTabs = (
    <div className="flex border-b border-slate-200 text-sm dark:border-slate-800" role="group" aria-label="清單">
      {([["points", "單一電錶異常", 0], ["balance", "總分錶平衡", openBalance]] as const).map(([q, label, n]) => (
        <button
          key={q}
          onClick={() => setQueue(q)}
          aria-pressed={queue === q}
          className={`-mb-px flex-1 border-b-2 px-2 py-2.5 ${queue === q ? "border-brand font-semibold" : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-100"}`}
        >
          {label}
          {n > 0 && <span className="ml-1.5 rounded-full bg-brand px-1.5 py-0.5 text-xs font-semibold text-white">{n}</span>}
        </button>
      ))}
    </div>
  );

  const C = STATUS_COLORS[dark ? "dark" : "light"];
  const layerDefs: { key: keyof Layers; label: string; swatch: JSX.Element }[] = [
    { key: "raw", label: "原始資料", swatch: <span className="inline-block w-5 border-t-2 border-dashed" style={{ borderColor: C.RAW }} /> },
    {
      key: "effective",
      label: "當前生效",
      swatch: (
        <span className="flex gap-0.5">
          {(["RAW_VALID", "ESTIMATED", "EDITED"] as const).map((s) => (
            <span key={s} className="inline-block h-0.5 w-2.5 rounded" style={{ background: C[s] }} />
          ))}
        </span>
      ),
    },
    { key: "unresolved", label: "未解決異常", swatch: <span style={{ color: C.FAILED_UNRESOLVED }}>{STATUS_ICON.FAILED_UNRESOLVED}</span> },
    { key: "limit", label: "額定上限", swatch: <span className="inline-block w-5 border-t border-dashed" style={{ borderColor: C.FAILED_UNRESOLVED }} /> },
  ];

  return (
    <div className="flex h-full flex-col">
      {/* Header */}
      <header className="no-print flex flex-wrap items-center gap-3 border-b border-slate-200 bg-white px-4 py-2.5 dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-brand text-white">⚡</span>
          <div>
            <h1 className="text-sm font-semibold leading-tight">EMS 資料品質覆核後台</h1>
            <p className="text-xs text-slate-500">ETL · VEE（Validation / Estimation / Editing）</p>
          </div>
        </div>
        <nav className="ml-4 flex overflow-hidden rounded-lg border border-slate-200 text-sm dark:border-slate-700" aria-label="功能">
          {([...(canWrite && setup && (setup.remaining > 0 || view === "setup") ? [["setup", "開始使用"]] : []), ["review", "VEE 覆核"], ["conflicts", "補傳比對"], ["health", "資料體檢"], ["report", "月報與匯出"], ["settings", "設定"], ...(isAdmin ? [["users", "使用者"]] : [])] as [View, string][]).map(([v, label]) => (
            <button
              key={v}
              onClick={() => setView(v)}
              aria-current={view === v ? "page" : undefined}
              className={`px-3 py-1.5 ${view === v ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}
            >
              {label}
              {v === "setup" && !!setup?.remaining && (
                <span className="ml-1.5 rounded-full bg-brand px-1.5 py-0.5 text-xs font-semibold text-white" title="還沒完成的步驟">{setup.remaining}</span>
              )}
              {v === "conflicts" && !!workspace?.open_conflicts && (
                <span className="ml-1.5 rounded-full bg-brand px-1.5 py-0.5 text-xs font-semibold text-white">{workspace.open_conflicts.toLocaleString()}</span>
              )}
              {v === "report" && !!workspace?.pending_closings && (
                <span className="ml-1.5 rounded-full bg-brand px-1.5 py-0.5 text-xs font-semibold text-white" title="待審核的月結">{workspace.pending_closings}</span>
              )}
            </button>
          ))}
        </nav>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          {view === "review" && canWrite && (<>
          <button
            className="btn btn-ghost"
            disabled={!!busy}
            onClick={() => run("執行驗證", async () => {
              const r = await api.validate();
              return `驗證完成：新增 ${r.inserted} 個區間，其中 ${r.flagged} 筆標記異常`;
            })}
          >
            {busy === "執行驗證" ? "驗證中…" : "▶ 執行驗證"}
          </button>
          <button
            className="btn btn-ghost"
            disabled={!!busy}
            onClick={() => run("自動推估", async () => {
              const r = await api.estimate();
              return `自動推估完成：${r.runs} 個事件，依電錶總量分攤 ${r.allocated_points} 筆、線性內插 ${r.linear_points} 筆、同類日 ${r.like_day_points} 筆${r.skipped_points ? `、無法推估 ${r.skipped_points} 筆` : ""}`;
            })}
          >
            {busy === "自動推估" ? "推估中…" : "⚙ 執行自動推估"}
          </button>
          {isAdmin && <button
            className="btn btn-danger"
            disabled={!!busy || !workspace}
            onClick={() => {
              if (!workspace || !window.confirm(resetWarning)) return;
              setSelection(null);
              setActiveEvent(null);
              setFilters((f) => ({ ...f, meter_id: "" }));
              run("重置資料", async () => {
                const r = await api.reset(false, !workspace.demo);
                return `已重新產生 ${r.seed.raw_rows.toLocaleString()} 筆原始資料並完成驗證`;
              });
            }}
          >
            {busy === "重置資料" ? "重置中…" : "↺ 重置 Mock 資料"}
          </button>}
          </>)}
          <button className="btn btn-ghost !px-2.5" onClick={() => setDark((d) => !d)} title="切換深色／淺色">
            {dark ? "☀" : "☾"}
          </button>
          <AccountMenu user={user} onSignOut={onSignOut} />
        </div>
      </header>

      {backendDown && (
        <div className="border-b border-red-200 bg-red-50 px-4 py-2 text-sm text-red-700 dark:border-red-900 dark:bg-red-950/50 dark:text-red-300">
          無法連線到後端 API（http://127.0.0.1:8000）。請先啟動 backend：<code className="font-mono">uvicorn app.main:app --reload</code>
          <button className="ml-3 underline" onClick={refresh}>重試</button>
        </div>
      )}

      {view === "setup" && canWrite ? (
        <SetupPage
          status={setup}
          role={user.role}
          onChanged={() => {
            setSelection(null);
            setActiveEvent(null);
            setFocus(null);
            setFilters((f) => ({ ...f, meter_id: "" }));
            refresh();
          }}
          onReview={() => setView("review")}
          onConflicts={() => setView("conflicts")}
          onReport={() => setView("report")}
        />
      ) : view === "users" && isAdmin ? <UsersPage me={user} /> : view === "report" ? (
        <ReportPage user={user} dark={dark} meters={meters} reasonLabels={reasonLabels} onClosing={refresh} />
      ) : view === "settings" ? (
        <SettingsPage canEdit={isAdmin} onChanged={refresh} onGuide={canWrite ? () => setView("setup") : undefined} />
      ) : view === "conflicts" ? (
        <ConflictsPage
          dark={dark}
          readOnly={!canWrite}
          onResolved={refresh}
          onShow={(m, mt, start, end) => {
            setView("review");
            focusOn(m, mt, start, end);
          }}
        />
      ) : view === "health" ? (
        <HealthCheckPage
          dark={dark}
          role={user.role}
          demo={workspace?.demo ?? false}
          onImported={() => {
            setSelection(null);
            setActiveEvent(null);
            setFocus(null);
            setFilters((f) => ({ ...f, meter_id: "" }));
            refresh();
          }}
          onReview={() => setView("review")}
          onConflicts={() => setView("conflicts")}
        />
      ) : (<>
      <KpiBar kpi={kpi} dark={dark} scope={kpiScope} meterName={meter?.name} meterCount={meters.length} onScope={setKpiScope} />

      <main className="grid min-h-0 flex-1 grid-cols-[340px_minmax(0,1fr)] gap-4 p-4">
        {queue === "balance" ? (
          <>
            <BalanceQueue groups={groups} activeId={balanceEvent} onPick={setBalanceEvent} dark={dark} tabs={queueTabs} />
            <BalancePanel
              groups={groups}
              activeId={balanceEvent}
              canWrite={canWrite}
              dark={dark}
              onChanged={(text) => {
                notify("ok", text);
                refresh();
              }}
              onShow={(m, start, end) => {
                setQueue("points");
                setActiveEvent(null);
                focusOn(m, "kWh_import", start, end);
              }}
            />
          </>
        ) : (<>
        <ExceptionQueue
          events={events}
          meters={meters}
          anomalyFlags={meta?.anomaly_flags ?? []}
          filters={filters}
          onFilters={setFilters}
          activeId={activeEvent}
          onPick={pickEvent}
          dark={dark}
          tabs={queueTabs}
        />

        <section className="panel flex min-h-0 flex-col">
          {/* chart toolbar */}
          <div className="flex flex-wrap items-center gap-3 border-b border-slate-200 px-4 py-2.5 dark:border-slate-800">
            <select className="field !w-auto" value={meterId} onChange={(e) => changeSeries(e.target.value, metric)}>
              {meters.map((m) => (
                <option key={m.meter_id} value={m.meter_id}>
                  {m.is_main_meter ? "◉ " : "└ "}{m.name}{m.max_rated_kw !== null ? `（${m.max_rated_kw} kW）` : ""}
                </option>
              ))}
            </select>
            <div className="flex overflow-hidden rounded-lg border border-slate-200 text-sm dark:border-slate-700">
              {(["kW_demand", "kWh_import"] as MetricType[]).map((mt) => (
                <button
                  key={mt}
                  onClick={() => changeSeries(meterId, mt)}
                  className={`px-3 py-1.5 ${metric === mt ? "bg-slate-800 text-white dark:bg-slate-200 dark:text-slate-900" : "hover:bg-slate-50 dark:hover:bg-slate-800"}`}
                >
                  {METRIC_LABEL[mt]}
                </button>
              ))}
            </div>

            <div className="flex flex-wrap items-center gap-1 text-xs" role="group" aria-label="圖層">
              {layerDefs.map((l) => (
                <label
                  key={l.key}
                  className={`flex cursor-pointer select-none items-center gap-1.5 rounded-md px-2 py-1 transition ${
                    layers[l.key] ? "text-slate-700 dark:text-slate-200" : "text-slate-400 line-through"
                  } hover:bg-slate-100 dark:hover:bg-slate-800`}
                >
                  <input
                    type="checkbox"
                    className="sr-only"
                    checked={layers[l.key]}
                    onChange={(e) => setLayers({ ...layers, [l.key]: e.target.checked })}
                  />
                  {l.swatch}
                  {l.label}
                </label>
              ))}
            </div>

            <div className="ml-auto flex items-center gap-2">
              <button
                className={`btn ${brushMode ? "btn-primary" : "btn-ghost"}`}
                onClick={() => setBrushMode((b) => !b)}
                aria-pressed={brushMode}
                title="開啟後在圖上拖曳以選取時間區間"
              >
                ⬚ 框選{brushMode ? "中" : ""}
              </button>
              <button
                className="btn btn-ghost"
                onClick={() => setFocus({ start: 0, end: 8.64e15, key: Date.now() })}
                title="顯示完整期間"
              >
                ⤢ 全部
              </button>
              <button className="btn btn-ghost" onClick={() => setAuditOpen(true)} disabled={!meter}>
                🕘 查看歷史
              </button>
            </div>
          </div>

          <div className="relative min-h-0 flex-1 px-2 pt-2">
            <TimeSeriesChart
              series={seriesMatches ? series : null}
              dark={dark}
              layers={layers}
              selection={selection}
              brushMode={brushMode}
              focus={focus}
              onSelect={(s) => {
                setSelection(s);
                if (!s) setActiveEvent(null);
              }}
            />
            {!seriesMatches && (
              <div className="absolute inset-0 flex items-center justify-center text-sm text-slate-400">載入中…</div>
            )}
          </div>

          <EditToolbar
            selection={selection}
            points={selectedPoints}
            metric={metric}
            dark={dark}
            readOnly={!canWrite}
            onAction={setDialog}
            onClear={() => {
              setSelection(null);
              setActiveEvent(null);
            }}
          />
        </section>
        </>)}
      </main>

      {dialog && meter && selection && seriesMatches && meta && (
        <EditDialog
          action={dialog}
          meter={meter}
          metric={metric}
          unit={series!.unit}
          selection={selection}
          points={selectedPoints}
          reasonCodes={meta.reason_codes}
          dark={dark}
          actor={`${user.display_name}（${user.username}）`}
          onClose={() => setDialog(null)}
          onSubmit={submitEdit}
        />
      )}

      <AuditDrawer
        open={auditOpen}
        meter={meter}
        metric={metric}
        selection={selection}
        refreshKey={refreshKey}
        reasonLabels={reasonLabels}
        dark={dark}
        onClose={() => setAuditOpen(false)}
        onFocus={(mt, start, end) => {
          setAuditOpen(false);
          focusOn(meterId, mt, start, end);
        }}
      />

      </>)}

      {toast && (
        <div
          role="status"
          className={`fixed bottom-5 left-1/2 z-50 max-w-xl -translate-x-1/2 rounded-lg px-4 py-2.5 text-sm shadow-lg ${
            toast.kind === "ok" ? "bg-slate-900 text-white dark:bg-slate-100 dark:text-slate-900" : "bg-red-600 text-white"
          }`}
        >
          {toast.kind === "ok" ? "✓ " : "⚠ "}
          {toast.text}
        </div>
      )}
    </div>
  );
}
