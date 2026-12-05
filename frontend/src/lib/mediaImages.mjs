// Below-the-fold lazy load and one retry for same-origin media.
// No placeholder UI. The existing spinner and outage screen stay as they are.

export function withImageParam(src, name, value) {
  try {
    const url = new URL(src, "https://kinkvault.online");
    if (url.searchParams.has(name)) return src;
    url.searchParams.set(name, String(value));
    return `${url.pathname}${url.search}${url.hash}`;
  } catch {
    return src;
  }
}

export function retrySrc(src) {
  if (!src || !src.includes("/api/files/") || /(?:\?|&)retry=1(?:&|$)/.test(src)) return "";
  return withImageParam(src, "retry", "1");
}

function absolute(img) {
  try {
    return new URL(img.getAttribute("src") || img.src, window.location.href).href;
  } catch {
    return "";
  }
}

function tune(img) {
  if (!(img instanceof HTMLImageElement)) return;
  if (!img.dataset.kvTuned) {
    img.dataset.kvTuned = "1";
    if (!img.getAttribute("decoding")) img.decoding = "async";
  }
  if (!img.hasAttribute("loading")) {
    const top = img.getBoundingClientRect().top;
    if (top >= window.innerHeight * 0.9) img.loading = "lazy";
  }
  const src = img.getAttribute("src") || "";
  if (!src.includes("/api/files/") || src.includes("/thumbs/") || img.dataset.kvW === "1") return;
  if (img.complete && img.naturalWidth > 0) return;
  const box = img.getBoundingClientRect();
  if (box.width < 16 || box.width > 480) return;
  const px = Math.min(480, Math.max(16, Math.round(box.width * Math.min(window.devicePixelRatio || 1, 2))));
  img.dataset.kvW = "1";
  const next = withImageParam(absolute(img), "w", px);
  if (next && next !== img.getAttribute("src")) img.src = next;
}

export function installMediaImages() {
  if (typeof document === "undefined" || document.documentElement.dataset.kvMediaImages === "1") return;
  document.documentElement.dataset.kvMediaImages = "1";
  const scan = () => document.querySelectorAll("img").forEach(tune);
  scan();
  const observer = new MutationObserver((records) => {
    for (const record of records) {
      record.addedNodes.forEach((node) => {
        if (node instanceof HTMLImageElement) tune(node);
        else if (node.querySelectorAll) node.querySelectorAll("img").forEach(tune);
      });
    }
  });
  observer.observe(document.documentElement, { childList: true, subtree: true });
  window.addEventListener("load", scan);
  document.addEventListener("error", (event) => {
    const img = event.target;
    if (!(img instanceof HTMLImageElement) || img.dataset.kvRetry === "1") return;
    const next = retrySrc(absolute(img));
    if (!next) return;
    img.dataset.kvRetry = "1";
    img.src = next;
  }, true);
}
