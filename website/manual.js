/* Shared by manual.html, manual-cn.html and manual-en.html */
const box = document.querySelector(".toc details");
if (matchMedia("(max-width:860px)").matches) box.open = false;
addEventListener("beforeprint", () => document.querySelectorAll("img[loading]").forEach((i) => { i.loading = "eager"; }));
const links = [...document.querySelectorAll(".toc a")];
const parts = links.map((a) => document.querySelector(a.getAttribute("href")));
const mark = () => {
  let n = 0;
  parts.forEach((s, i) => { if (s.getBoundingClientRect().top < 140) n = i; });
  if (innerHeight + scrollY >= document.documentElement.scrollHeight - 4) n = parts.length - 1;
  links.forEach((a, i) => (i === n ? a.setAttribute("aria-current", "true") : a.removeAttribute("aria-current")));
};
addEventListener("scroll", mark, { passive: true });
mark();

/* the homepage opens in the language of the manual; switching keeps the section */
const langs = document.querySelectorAll(".lang a");
try { localStorage.setItem("veelab.lang", document.querySelector(".lang a[aria-current]").dataset.l); } catch (e) {}
langs.forEach((a) => a.addEventListener("click", () => { a.hash = links.find((x) => x.hasAttribute("aria-current"))?.hash ?? ""; }));
