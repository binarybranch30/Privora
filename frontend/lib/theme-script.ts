// Plain module (no "use client") so the server layout can inline it.

const KEY = "privora-theme";

/** Runs before first paint (see app/layout.tsx). Keep it tiny and dependency-free. */
export const THEME_SCRIPT = `(function(){try{var d=document.documentElement,t=localStorage.getItem("${KEY}");` +
  `if(t!=="light"&&t!=="dark")t=matchMedia("(prefers-color-scheme: dark)").matches?"dark":"light";d.dataset.theme=t;` +
  `var m=localStorage.getItem("privora-motion");if(m!=="full"&&m!=="calm")m=matchMedia("(prefers-reduced-motion: reduce)").matches?"calm":"full";d.dataset.motion=m}catch(e){}})()`;
