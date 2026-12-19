import { useEffect, useState } from "react";
import api from "../lib/api";
import { Link, useSearchParams } from "react-router-dom";
import { BookOpen, ArrowLeft } from "lucide-react";
import { historyStories, publishedHistory } from "./kinkHistoryStories.mjs";

const formatDate = (date) => new Date(date + "T12:00:00Z").toLocaleDateString("en-US", {
  month: "long", day: "numeric", year: "numeric", timeZone: "UTC",
});

export default function KinkHistory() {
  const [params] = useSearchParams();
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
        <p className="mt-2 text-sm text-slate-300">Daily stories about the people, places, and archives of queer kink culture.</p>
      </header>
      {requested && <Link className="kv-button inline-flex min-h-11 items-center gap-2" to="/kink-history">
        <ArrowLeft aria-hidden="true" size={16} /> Latest story
      </Link>}
      {current ? (
        <article className="space-y-4 rounded-2xl border border-blue-400/25 bg-[#091627] p-5 sm:p-7">
          <p className="text-sm text-sky-300"><time dateTime={current.date}>{formatDate(current.date)}</time> · AI-written</p>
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
              {story.title}<time className="text-slate-300" dateTime={story.date}>{formatDate(story.date)}</time>
            </Link>
          </li>
        ))}</ul>
      </section>}
    </div>
  );
}
