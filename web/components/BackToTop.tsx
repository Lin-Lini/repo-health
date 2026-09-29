"use client";

import { useEffect, useState, type CSSProperties } from "react";

export function BackToTop() {
  const [scroll, setScroll] = useState({ visible: false, progress: 0 });

  useEffect(() => {
    let frame = 0;
    const update = () => {
      frame = 0;
      const max = Math.max(document.documentElement.scrollHeight - window.innerHeight, 1);
      const next = {
        visible: window.scrollY > 640,
        progress: Math.round(Math.min(100, (window.scrollY / max) * 100)),
      };
      setScroll((current) => current.visible === next.visible && current.progress === next.progress ? current : next);
    };
    const schedule = () => {
      if (!frame) frame = window.requestAnimationFrame(update);
    };
    schedule();
    window.addEventListener("scroll", schedule, { passive: true });
    window.addEventListener("resize", schedule);
    return () => {
      window.removeEventListener("scroll", schedule);
      window.removeEventListener("resize", schedule);
      if (frame) window.cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <button
      type="button"
      className="back-to-top focus-ring"
      data-visible={scroll.visible}
      aria-label="Наверх страницы"
      title="Наверх страницы"
      tabIndex={scroll.visible ? 0 : -1}
      style={{ "--scroll-progress": `${scroll.progress}%` } as CSSProperties}
      onClick={() => {
        window.history.replaceState(null, "", window.location.pathname + window.location.search);
        window.scrollTo({
          top: 0,
          behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth",
        });
      }}
    >
      <span aria-hidden="true">↑</span>
    </button>
  );
}
