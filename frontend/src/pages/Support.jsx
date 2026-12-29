import { useCallback, useEffect, useRef, useState } from "react";
import { CalendarDays, Heart, Loader2, Settings2, ExternalLink } from "lucide-react";
import { Link, useSearchParams } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import api, { formatApiError } from "../lib/api";

const money = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" });
const dollars = (cents) => money.format(cents / 100);
const monthLabel = (month) => new Intl.DateTimeFormat("en-US", {
  month: "long", year: "numeric", timeZone: "UTC",
}).format(new Date(month + "-01T00:00:00Z"));
const toCents = (value) => {
  if (!/^\d+(\.\d{1,2})?$/.test(value.trim())) return null;
  const cents = Math.round(Number(value) * 100);
  return Number.isSafeInteger(cents) && cents <= 100000000 ? cents : null;
};
const inputClass = "w-full px-3 py-2.5 mt-1 rounded-lg border border-white/[0.12] bg-black/30 text-white focus:outline-none focus:border-[#007BFF]";

function StripeContribution({ funding, user }) {
  const [amount, setAmount] = useState(500);
  const [custom, setCustom] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const requestRef = useRef(null);
  const selectedCents = custom ? toCents(custom) : amount;
  const valid = selectedCents !== null && selectedCents >= 100 && selectedCents <= 100000;
  const start = async () => {
    if (!valid || busy) return;
    setBusy(true);
    setError("");
    try {
      if (requestRef.current?.amount !== selectedCents) {
        requestRef.current = { amount: selectedCents, id: crypto.randomUUID() };
      }
      const { data } = await api.post("/community-funding/checkout", {
        amount_cents: selectedCents, request_id: requestRef.current.id,
      });
      const destination = new URL(data.checkout_url);
      if (destination.origin !== "https://checkout.stripe.com") throw new Error("Invalid checkout destination");
      window.location.assign(destination.href);
    } catch (err) {
      setError(formatApiError(err.response?.data?.detail || "Could not open Stripe Checkout. Please try again."));
      setBusy(false);
    }
  };
  if (!user) return (
    <Link to="/login?next=/support" className="mt-6 w-full flex justify-center py-3.5 rounded-xl bg-[#007BFF] hover:bg-[#005FC8] text-white font-semibold">
      Sign in to contribute
    </Link>
  );
  return (
    <div className="mt-6 pt-5 border-t border-white/[0.08]" data-testid="stripe-contribution">
      {funding.stripe_mode === "test" && <p className="mb-3 text-xs text-[#FBBF24]">Stripe test mode (admins only). No real payments or funding credits.</p>}
      <h3 className="text-sm font-semibold text-white">Choose a contribution</h3>
      <div className="grid grid-cols-4 gap-2 mt-3">
        {[100, 500, 1000, 2000].map((cents) => <button type="button" key={cents}
          onClick={() => { setAmount(cents); setCustom(""); }}
          disabled={busy} aria-pressed={!custom && amount === cents}
          className={`py-3 rounded-lg border font-semibold text-sm text-white ${!custom && amount === cents ? "border-[#007BFF] bg-[#007BFF]/15" : "border-white/[0.12]"}`}>
          {dollars(cents)}
        </button>)}
      </div>
      <label className="block text-xs mt-3 text-[#9CA3AF]">Custom amount (USD)
        <input className={inputClass} value={custom} onChange={(e) => setCustom(e.target.value)} inputMode="decimal" placeholder="Optional" disabled={busy} data-testid="stripe-custom-amount"/>
      </label>
      {custom && !valid && <p className="text-xs text-[#FBBF24] my-2">Enter an amount between $1 and $1,000.</p>}
      <button type="button" onClick={start} disabled={busy || !valid} data-testid="stripe-checkout"
        className="mt-4 w-full flex items-center justify-center gap-2 py-3.5 rounded-xl bg-[#007BFF] hover:bg-[#005FC8] text-white font-semibold disabled:opacity-50">
        {busy ? "Opening Stripe…" : valid ? `Contribute ${dollars(selectedCents)}` : "Contribute"} <ExternalLink size={16} aria-hidden="true"/>
      </button>
      {error && <p role="alert" className="mt-2 text-sm text-[#FBBF24]">{error}</p>}
      <p className="text-center text-xs text-[#9CA3AF] mt-2">Secure, one-time payment through Stripe Checkout.</p>
    </div>
  );
}

function FundingEditor({ funding, onSaved, onReset }) {
  const [goal, setGoal] = useState((funding.goal_cents / 100).toFixed(2));
  const [raised, setRaised] = useState(((funding.manual_raised_cents ?? funding.raised_cents) / 100).toFixed(2));
  const [url, setUrl] = useState(funding.contribution_url || "");
  const [saving, setSaving] = useState(false);
  const [feedback, setFeedback] = useState("");
  const [checkingStripe, setCheckingStripe] = useState(false);
  const [stripeCheck, setStripeCheck] = useState("");
  const checkStripe = async () => {
    setCheckingStripe(true);
    setStripeCheck("");
    try {
      const { data } = await api.get("/admin/community-funding/stripe/status");
      if (!data.configured) setStripeCheck(data.detail);
      else if (!data.account_matches) setStripeCheck("Account mismatch: the API key does not belong to the configured Stripe account.");
      else if (!data.charges_enabled) setStripeCheck("Correct Stripe account connected, but Stripe reports that charges are disabled.");
      else if (!data.webhook_secret_configured) setStripeCheck("Correct Stripe account connected. Add the webhook signing secret to finish setup.");
      else setStripeCheck(`Correct Stripe account connected (${data.mode} mode). Charges enabled and webhook secret configured. Actual webhook delivery still needs verification.`);
    } catch (error) {
      setStripeCheck(formatApiError(error.response?.data?.detail || "Unable to check the Stripe connection."));
    } finally { setCheckingStripe(false); }
  };
  const submit = async (event) => {
    event.preventDefault();
    const goalCents = toCents(goal), raisedCents = toCents(raised);
    if (goalCents === null || goalCents < 100 || raisedCents === null) {
      setFeedback("Enter a goal of at least $1 and a nonnegative amount raised (up to $1,000,000 each, with at most two decimal places).");
      return;
    }
    setSaving(true);
    setFeedback("");
    try {
      const { data } = await api.put("/admin/community-funding", {
        month: funding.month, goal_cents: goalCents, raised_cents: raisedCents,
        contribution_url: url.trim(),
      });
      onSaved(data);
      setFeedback("Funding settings saved.");
    } catch (error) {
      setFeedback(formatApiError(error.response?.data?.detail || "Could not save funding settings."));
      if (error.response?.status === 409) onReset();
    } finally {
      setSaving(false);
    }
  };
  return (
    <form onSubmit={submit} className="mt-6 border border-white/[0.08] bg-[#0F1117] rounded-2xl p-5 sm:p-6 space-y-4" data-testid="funding-editor">
      <h2 className="text-lg font-semibold text-white flex items-center gap-2"><Settings2 size={18} /> Manage community funding</h2>
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
        <label className="block text-sm text-[#C9CAD1]">Monthly goal (USD)
          <input required value={goal} onChange={(e) => setGoal(e.target.value)} inputMode="decimal" className={inputClass} disabled={saving} data-testid="funding-goal-input" />
        </label>
        <label className="block text-sm text-[#C9CAD1]">Manual net support this month (USD)
          <input required value={raised} onChange={(e) => setRaised(e.target.value)} inputMode="decimal" className={inputClass} disabled={saving} data-testid="funding-raised-input" />
        </label>
      </div>
      <p className="text-xs text-[#9CA3AF]">Record contributions received outside the integrated Stripe checkout, after fees and refunds. Verified Stripe payments are added automatically; do not enter them here. The goal stays the same each month.</p>
      <label className="block text-sm text-[#C9CAD1]">Public contribution link (optional)
        <input type="url" value={url} onChange={(e) => setUrl(e.target.value)} maxLength={2048} placeholder="https://…" className={inputClass} disabled={saving} data-testid="funding-link-input" />
      </label>
      <p className="text-xs text-[#9CA3AF]">Optional fallback when the integrated Stripe checkout is disabled. Do not enter private payment credentials here. Stripe mode: {funding.stripe_mode || "disabled"}.</p>
      <button type="submit" disabled={saving} className="w-full sm:w-auto rounded-xl px-5 py-3 font-semibold text-sm text-white bg-[#007BFF] hover:bg-[#005FC8] disabled:opacity-60" data-testid="funding-save">{saving ? "Saving…" : "Save funding settings"}</button>
      {feedback && <p role="status" className="text-sm text-[#C9CAD1]">{feedback}</p>}
      <div className="pt-4 border-t border-white/[0.08]">
        <button type="button" onClick={checkStripe} disabled={checkingStripe} className="rounded-lg px-4 py-2 border border-white/[0.12] font-semibold text-sm text-white disabled:opacity-50" data-testid="stripe-check-connection">
          {checkingStripe ? "Checking Stripe…" : "Check Stripe connection"}
        </button>
        {stripeCheck && <p role="status" className="mt-2 text-sm text-[#C9CAD1]">{stripeCheck}</p>}
      </div>
    </form>
  );
}

export default function Support() {
  const { user } = useAuth();
  const [params] = useSearchParams();
  const [funding, setFunding] = useState(null);
  const [error, setError] = useState(false);
  const serial = useRef(0);
  const load = useCallback(async () => {
    const request = ++serial.current;
    try {
      const { data } = await api.get("/community-funding");
      if (request === serial.current) { setFunding(data); setError(false); }
    } catch {
      if (request === serial.current) setError(true);
    }
  }, []);
  useEffect(() => {
    load();
    const refresh = () => { if (!document.hidden) load(); };
    const timer = window.setInterval(refresh, 60000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      ++serial.current;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [load]);
  const onSaved = (data) => { ++serial.current; setFunding(data); setError(false); };
  const percentage = funding ? Math.floor(funding.raised_cents * 100 / funding.goal_cents) : 0;
  const nativeApp = /KinkVaultNative\//.test(navigator.userAgent);
  const stripeAvailable = !nativeApp && (funding?.stripe_mode === "live" || (funding?.stripe_mode === "test" && user?.role === "admin"));
  const contributionUrl = funding?.stripe_mode === "disabled" ? funding.contribution_url : "";
  const targetHost = (() => {
    if (!contributionUrl) return "";
    try {
      const parsed = new URL(contributionUrl);
      return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed.hostname : "";
    } catch { return ""; }
  })();

  return (
    <div className="kv-support-workspace max-w-2xl mx-auto px-4 sm:px-6 pt-8 pb-20" data-testid="support-page">
      <header className="text-center mb-8">
        <span className="inline-flex w-14 h-14 rounded-2xl bg-[#007BFF] items-center justify-center mb-4">
          <Heart size={26} className="text-white" fill="white" aria-hidden="true" />
        </span>
        <h1 className="font-heading text-3xl sm:text-5xl uppercase tracking-tight text-white leading-none">Support KinkVault</h1>
        <p className="text-[#9CA3AF] text-sm mt-4 max-w-md mx-auto">KinkVault is independently funded. Voluntary contributions help cover hosting, media storage, bandwidth and ongoing maintenance. There is never any obligation to contribute.</p>
      </header>
      {params.get("checkout") === "complete" && <p role="status" className="mb-4 rounded-xl border border-white/10 p-4 text-sm text-[#C9CAD1]">Thanks for supporting KinkVault. Confirmed live payments will appear in the tracker once verified by Stripe.</p>}
      {params.get("checkout") === "cancelled" && <p role="status" className="mb-4 rounded-xl border border-white/10 p-4 text-sm text-[#C9CAD1]">Checkout closed. Only verified payments count toward the goal.</p>}
      {error && <div role="alert" className="mb-4 rounded-xl border border-white/10 p-4 text-sm text-[#C9CAD1]">Unable to refresh funding totals. <button type="button" onClick={load} className="underline text-[var(--kv-link)]">Try again</button></div>}
      {!funding && !error && <div role="status" className="py-12 flex justify-center"><Loader2 size={28} className="animate-spin text-[#007BFF]" aria-label="Loading funding tracker" /></div>}
      {funding && (
        <>
          <section className="bg-[#0F1117] border border-white/[0.08] rounded-2xl p-5 sm:p-7" aria-labelledby="funding-heading" data-testid="funding-tracker">
            <div className="flex items-center justify-between gap-3 flex-wrap">
              <h2 id="funding-heading" className="text-sm font-semibold text-white">Monthly funding goal</h2>
              <span className="text-xs text-[#9CA3AF]">{monthLabel(funding.month)}</span>
            </div>
            <div className="flex items-baseline gap-2 flex-wrap mt-4">
              <span className="text-4xl font-bold text-white tabular-nums" data-testid="funding-raised">{dollars(funding.raised_cents)}</span>
              <span className="text-sm text-[#9CA3AF]">of {dollars(funding.goal_cents)} goal</span>
            </div>
            <div role="progressbar" aria-label="Monthly operating costs covered" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.min(100, percentage)} aria-valuetext={`${percentage}% of goal`} className="h-3 w-full rounded-full overflow-hidden bg-white/[0.08] mt-4">
              <div className="h-full rounded-full bg-[#007BFF] transition-all" style={{ width: Math.min(100, percentage) + "%" }} />
            </div>
            <div className="flex justify-between gap-3 flex-wrap mt-3 text-xs text-[#9CA3AF]">
              <span>{percentage}% of goal recorded</span>
              <span>{funding.raised_cents >= funding.goal_cents ? "Goal reached — thank you!" : dollars(funding.goal_cents - funding.raised_cents) + " remaining"}</span>
            </div>
            <div className="mt-5 pt-4 border-t border-white/[0.08] flex items-center gap-3 text-white">
              <CalendarDays size={20} className="text-[#6AA8FF] shrink-0" aria-hidden="true" />
              <div>
                <p className="text-sm font-semibold" data-testid="funding-days">{funding.days_remaining} {funding.days_remaining === 1 ? "day" : "days"} until the month resets</p>
                <p className="text-xs text-[#9CA3AF]">Resets on the first of each month, Central Time.</p>
              </div>
            </div>
            <p className="text-xs text-[#9CA3AF] mt-4">Totals include recorded net support and verified Stripe contributions after processing fees, refunds and payment disputes.</p>
            {stripeAvailable && <StripeContribution funding={funding} user={user} />}
            {!stripeAvailable && !nativeApp && targetHost && (
              <a href={contributionUrl} target="_blank" rel="noopener noreferrer" className="mt-6 w-full flex items-center justify-center gap-2 py-3.5 rounded-xl bg-[#007BFF] hover:bg-[#005FC8] text-white font-semibold" data-testid="funding-contribute">Contribute <ExternalLink size={16} aria-hidden="true" /></a>
            )}
            {!stripeAvailable && (!nativeApp && targetHost ? <p className="text-center text-xs text-[#9CA3AF] mt-2 break-all">Opens {targetHost} in a new tab.</p> : <p className="mt-6 text-center text-sm text-[#9CA3AF]">{nativeApp ? "Contribution links are not available in the app." : "A contribution method has not been configured yet. Thank you for being part of the community."}</p>)}
            <p className="text-center text-xs text-[#9CA3AF] mt-4">Voluntary support does not change access to KinkVault.</p>
          </section>
          {user?.role === "admin" && !nativeApp && <FundingEditor key={funding.month} funding={funding} onSaved={onSaved} onReset={load} />}
        </>
      )}
    </div>
  );
}
