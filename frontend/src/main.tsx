import React from "react";
import ReactDOM from "react-dom/client";
import AuthGate from "./auth/AuthGate";
import "./index.css";

const render = (app: React.ReactNode) =>
  ReactDOM.createRoot(document.getElementById("root")!).render(<React.StrictMode>{app}</React.StrictMode>);

// `vite build --mode demo` makes the online demo; the bar is not part of the normal build
if (import.meta.env.MODE === "demo") import("./DemoFrame").then(({ default: DemoFrame }) => render(<DemoFrame><AuthGate /></DemoFrame>));
else render(<AuthGate />);
