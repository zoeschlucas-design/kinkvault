import { useEffect, useState } from "react";
import api, { formatApiError } from "../lib/api";
import { useAuth } from "../context/AuthContext";
import { Link, useSearchParams } from "react-router-dom";
import { BookOpen, ArrowLeft } from "lucide-react";
import { historyStories, publishedHistory } from "./kinkHistoryStories.mjs";

const formatDate = (story) => new Date(story.publishedAt || story.date + "T12:00:00Z").toLocaleString("en-US", {
  month: "long", day: "numeric", year: "numeric", timeZone: "UTC",
  ...(story.publishedAt && { hour: "numeric", minute: "2-digit", timeZoneName: "short" }),
});

export default function KinkHistory() {
  const [params, setParams] = useSearchParams();
  const { user } = useAuth();
  const isAdmin = user?.role === "admin";
  const [subjects, setSubjects] = useState([]);
  const [subject, setSubject] = useState("");
  const [generating, setGenerating] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    if (!isAdmin) return;
    const controller = new AbortController();
    api.get("/admin/kink-history/subjects", { signal: controller.signal })
      .then(({ data }) => setSubjects(data.subjects))
      .catch(() => { if (!controller.signal.aborted) setError("Could not load history subjects."); });
    return () => controller.abort();
  }, [isAdmin]);

  async function generateStory(event) {
    event.preventDefault();
    if (!subject || generating) return;
    setGenerating(true);
    setError("");
    try {
      const { data } = await api.post("/admin/kink-history/generate", { subject });
      setDaily((stories) => [data.story, ...stories.filter(({ id }) => id !== data.story.id)]);
      setParams({ story: data.story.id });
    } catch (err) {
      setError(err.response?.data?.detail ? formatApiError(err.response.data.detail) : "Could not generate a story.");
    } finally {
      setGenerating(false);
    }
  }
  const [daily, setDaily] = useState([]);
  useEffect(() => {
    const controller = new AbortController();
    api.get("/kink-history", { signal: controller.signal })
      .then(({ data }) => { if (Array.isArray(data.stories)) setDaily(data.stories); })
      .catch(() => {});
    return () => controller.abort();
  }, []);
  const stories = publishedHistory([...historyStories, ...daily]);
  const requested = params.get("story");
  const current = requested ? stories.find(({ id }) => id === requested) : stories[0];

  return (
    <div className="mx-auto max-w-4xl space-y-6 px-4 pb-20 pt-8 sm:px-6">
      <header className="rounded-2xl border border-blue-400/30 bg-gradient-to-br from-[#102b50] to-[#06101f] p-6 sm:p-8">
        <BookOpen aria-hidden="true" className="mb-3 text-sky-300" size={24} />
        <h1 className="text-3xl font-bold text-white sm:text-4xl">Queer Kink History</h1>
        <p className="mt-2 text-sm text-slate-300">New stories every eight hours about the people, places, and archives of queer kink culture.</p>
      </header>
      {isAdmin && <form className="flex flex-wrap items-end gap-3 rounded-xl border border-blue-400/25 p-4" onSubmit={generateStory}>
        <label className="flex flex-col gap-1 text-sm text-slate-200">
          Kink or fetish
          <select className="min-h-11 rounded-lg border border-blue-400/30 bg-[#091627] px-3 text-white"
            value={subject} onChange={(event) => setSubject(event.target.value)} disabled={generating}>
            <option value="">Choose a subject</option>
            {subjects.map(({ id, label }) => <option key={id} value={id}>{label}</option>)}
          </select>
        </label>
        <button type="submit" className="kv-button min-h-11" disabled={!subject || generating}>
          {generating ? "Generating…" : "Generate story now"}
        </button>
        {error && <p role="alert" className="w-full text-sm text-red-300">{error}</p>}
      </form>}
      {requested && <Link className="kv-button inline-flex min-h-11 items-center gap-2" to="/kink-history">
        <ArrowLeft aria-hidden="true" size={16} /> Latest story
      </Link>}
      {current ? (
        <article className="space-y-4 rounded-2xl border border-blue-400/25 bg-[#091627] p-5 sm:p-7">
          <p className="text-sm text-sky-300"><time dateTime={current.publishedAt || current.date}>{formatDate(current)}</time> · AI-written</p>
          <h2 className="text-2xl font-semibold text-white">{current.title}</h2>
          {current.image && <figure>
            <img src={current.image.src} alt={current.image.alt} loading="lazy" decoding="async" className="max-h-[24rem] w-full rounded-xl object-contain" />
            <figcaption className="mt-2 text-sm text-slate-300">
              <a className="underline" href={current.image.source}>{current.image.credit}</a>
              {" · "}<a className="underline" href={current.image.licenseUrl}>{current.image.license}</a>
            </figcaption>
          </figure>}
          {current.paragraphs.map((paragraph) => <p key={paragraph} className="leading-relaxed text-slate-200">{paragraph}</p>)}
          <section aria-label="Sources" className="border-t border-blue-400/20 pt-4">
            <h3 className="mb-2 font-semibold text-white">Sources</h3>
            <ul className="space-y-2">{current.sources.map(([name, url]) =>
              <li key={url}><a className="text-sky-300 underline" href={url}>{name}</a></li>)}</ul>
          </section>
        </article>
      ) : <p role="status" className="text-slate-300">{requested ? "This story is unavailable." : "The first story is coming soon."}</p>}
      {stories.length > 0 && <section>
        <h2 className="mb-3 text-xl font-semibold text-white">Story archive</h2>
        <ul className="space-y-2">{stories.map((story) => (
          <li key={story.id}>
            <Link to={`/kink-history?story=${encodeURIComponent(story.id)}`}
              className="flex min-h-11 flex-wrap items-center justify-between gap-2 rounded-xl border border-blue-400/20 bg-[#091627] px-4 py-3 text-sm text-white hover:border-sky-400">
              {story.title}<time className="text-slate-300" dateTime={story.publishedAt || story.date}>{formatDate(story)}</time>
            </Link>
          </li>
        ))}</ul>
      </section>}
    </div>
  );
}
