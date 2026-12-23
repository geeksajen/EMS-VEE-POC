import { useEffect, useState, type ReactNode } from "react";
import { DEMO_NOTICE_EVENT, handleDownloads } from "./demo";

/** The website remembers the visitor's language; the application itself is in Traditional Chinese only. */
const TEXT = {
  tw: {
    lang: "zh-Hant", tag: "線上示範", home: "回官網", manual: "使用手冊", manualUrl: "../manual.html",
    text: "全部是模擬資料，日期固定在 2026 年 12 月 15 日。可以自由瀏覽，但不能上傳檔案，修改也不會保存。電費單價尚未與台電公告原文核對。",
  },
  cn: {
    lang: "zh-Hans", tag: "在线演示", home: "回官网", manual: "使用手册", manualUrl: "../manual-cn.html",
    text: "全部是模拟数据，日期固定在 2026 年 12 月 15 日。可以自由浏览，但不能上传文件，修改也不会保存。电费单价尚未与台电公告原文核对。界面目前为繁体中文。",
  },
  en: {
    lang: "en", tag: "Online demo", home: "Website", manual: "Manual", manualUrl: "../manual-en.html",
    text: "All data is simulated and the date is fixed at 15 December 2026. Look around freely; uploads are off and changes are not saved. Tariff rates have not been checked against the original Taipower notice. The interface is in Traditional Chinese.",
  },
};

function language(): keyof typeof TEXT {
  try {
    const l = localStorage.getItem("veelab.lang");
    if (l === "tw" || l === "cn" || l === "en") return l;
  } catch { /* storage is off */ }
  return "tw";
}

export default function DemoFrame({ children }: { children: ReactNode }) {
  const [t] = useState(() => TEXT[language()]);
  const [notice, setNotice] = useState<string | null>(null);

  useEffect(() => {
    document.title = `${t.tag}｜EMS 資料品質覆核後台`;
    // the console is made for a computer screen; phones show it scaled down instead of cut off
    document.querySelector('meta[name="viewport"]')?.setAttribute("content", "width=1280");
  }, [t]);
  useEffect(() => handleDownloads(), []);
  useEffect(() => {
    let timer = 0;
    const show = (e: Event) => {
      setNotice((e as CustomEvent<string>).detail);
      clearTimeout(timer);
      timer = window.setTimeout(() => setNotice(null), 6000);
    };
    window.addEventListener(DEMO_NOTICE_EVENT, show);
    return () => { clearTimeout(timer); window.removeEventListener(DEMO_NOTICE_EVENT, show); };
  }, []);

  return (
    <div className="flex h-full flex-col">
      <aside lang={t.lang} aria-label={t.tag} className="no-print flex items-center gap-3 bg-slate-900 px-4 py-2 text-sm text-white dark:bg-slate-800">
        <strong className="shrink-0 rounded-full bg-brand px-2.5 py-0.5">{t.tag}</strong>
        <span className="min-w-0 flex-1">{t.text}</span>
        <a className="shrink-0 underline" href={t.manualUrl} target="_blank" rel="noreferrer">{t.manual}</a>
        <a className="shrink-0 underline" href="../">{t.home}</a>
      </aside>
      {/* a printed report must not pass for a real one */}
      <p className="hidden pb-2 text-sm print:block">線上示範：以下全部是模擬資料，電費單價尚未與台電公告原文核對。</p>
      <div className="print-flow min-h-0 flex-1">{children}</div>
      {notice && (
        <div role="status" className="no-print fixed bottom-20 left-1/2 z-50 max-w-xl -translate-x-1/2 rounded-lg bg-slate-900 px-4 py-2.5 text-sm text-white shadow-lg dark:bg-slate-100 dark:text-slate-900">
          {notice}
        </div>
      )}
    </div>
  );
}
