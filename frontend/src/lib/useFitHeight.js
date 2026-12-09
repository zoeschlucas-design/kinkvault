import { useCallback, useLayoutEffect, useRef, useState } from "react";

// Sizes an element to exactly fill the space between its own top edge and the top of the
// bottom nav strip (mobile/tablet), tracking the on-screen keyboard and layout shifts such as
// the announcement banner appearing or hiding. Also locks page scrolling so only inner panes scroll.
export const useFitHeight = ({ lockScroll = true } = {}) => {
  const ref = useRef(null);
  const [h, setH] = useState(null);
  const fitRef = useRef(() => {});

  // Callback ref: re-fit when the node mounts or is swapped (loading -> content).
  const setRef = useCallback((node) => {
    ref.current = node;
    if (node) fitRef.current();
  }, []);

  useLayoutEffect(() => {
    const vv = window.visualViewport;
    let raf = 0;
    const fit = () => {
      const el = ref.current;
      if (!el) return;
      const strip = document.querySelector('[data-testid="bottom-nav-strip"]');
      const stripShown = strip && getComputedStyle(strip).display !== "none";
      const nav = document.querySelector('[data-testid="mobile-bottom-nav"]');
      const navShown = nav && getComputedStyle(nav).display !== "none";
      const typing = document.documentElement.hasAttribute("data-kv-typing") && window.innerWidth < 1024;
      const keyboardOpen = !!vv && (window.innerHeight - vv.height > 120 || typing);
      if (!stripShown && !navShown && !keyboardOpen) {
        // Desktop: no bottom pill, leave the stylesheet height alone.
        setH((prev) => (prev === null ? prev : null));
        return;
      }
      const top = el.getBoundingClientRect().top;
      let limit;
      if (keyboardOpen) {
        limit = vv.offsetTop + vv.height;
      } else if (stripShown) {
        limit = strip.getBoundingClientRect().top;
      } else {
        const navBottom = Math.max(0, window.innerHeight - nav.getBoundingClientRect().bottom);
        limit = window.innerHeight - nav.getBoundingClientRect().height - navBottom;
      }
      const next = Math.max(260, Math.round(limit - top));
      setH((prev) => (prev === next ? prev : next));
    };
    const schedule = () => {
      if (raf) return;
      raf = requestAnimationFrame(() => { raf = 0; fit(); });
    };
    fitRef.current = schedule;
    fit();

    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(schedule) : null;
    if (ro) {
      ro.observe(document.documentElement);
      if (document.body) ro.observe(document.body);
      const layout = document.querySelector(".kv-community");
      if (layout) {
        ro.observe(layout);
        for (const child of layout.children) ro.observe(child);
      }
    }
    // Banner / header insertion or removal changes where the pane starts.
    const mo = typeof MutationObserver !== "undefined" ? new MutationObserver(schedule) : null;
    mo?.observe(document.body, { childList: true, subtree: true });

    window.addEventListener("resize", schedule);
    window.addEventListener("orientationchange", schedule);
    window.addEventListener("kv-holiday", schedule);
    window.addEventListener("kv-keyboard", schedule);
    vv?.addEventListener("resize", schedule);
    vv?.addEventListener("scroll", schedule);

    let prevOverflow;
    if (lockScroll) {
      window.scrollTo(0, 0);
      prevOverflow = document.body.style.overflow;
      document.body.style.overflow = "hidden";
    }
    return () => {
      if (raf) cancelAnimationFrame(raf);
      ro?.disconnect();
      mo?.disconnect();
      window.removeEventListener("resize", schedule);
      window.removeEventListener("orientationchange", schedule);
      window.removeEventListener("kv-holiday", schedule);
      window.removeEventListener("kv-keyboard", schedule);
      vv?.removeEventListener("resize", schedule);
      vv?.removeEventListener("scroll", schedule);
      if (lockScroll) document.body.style.overflow = prevOverflow;
    };
  }, [lockScroll]);

  return [setRef, h];
};
