import { useState, useEffect } from "react";

export default function AgeGate({ onConfirm }) {
  const [visible, setVisible] = useState(false);

  useEffect(() => {
    const ok = localStorage.getItem("kv_age_ok");
    if (!ok) setVisible(true);
  }, []);

  const confirm = () => {
    localStorage.setItem("kv_age_ok", "1");
    setVisible(false);
    onConfirm && onConfirm();
  };

  if (!visible) return null;

  return (
    <div
      data-testid="age-gate-modal"
      className="fixed inset-0 z-[100] flex items-center justify-center p-4 bg-[#0A1020]"
    >
      <img src="/heroes/hero-87.webp" alt="" aria-hidden="true" className="mx-gate-art" decoding="async" />
      <div aria-hidden="true" className="mx-gate-fade" />
      <div className="kv-age-panel kv-auth-panel relative p-8 sm:p-12 max-w-lg w-full text-center fade-up">
        <div className="kv-overline mb-4">EXPLICIT CONTENT · 18+</div>
        <h1 className="mx-title mx-gate-title text-[#EEF3FC] mb-4 break-words">
          Age Verification
        </h1>
        <p className="text-[#B9C6DC] text-sm mb-2">
          This site contains adult gay kink &amp; fetish material intended for mature audiences only.
        </p>
        <p className="text-[#8FA0BD] text-xs mb-8">
          By entering you confirm you are at least 18 years old (or the legal age in your jurisdiction) and consent to viewing explicit content.
        </p>
        <div className="flex flex-col gap-3">
          <button
            data-testid="age-gate-enter-btn"
            onClick={confirm}
            className="kv-button kv-button-primary w-full min-h-[52px] text-base"
          >
            I am 18 or older — Enter
          </button>
          <a
            href="https://www.google.com"
            data-testid="age-gate-exit-btn"
            className="kv-button w-full text-[#B9C6DC]"
          >
            Leave this site
          </a>
        </div>
      </div>
    </div>
  );
}
