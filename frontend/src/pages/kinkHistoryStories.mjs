const leather = ["Leather Archives & Museum", "https://leatherarchives.org/"];
const glbt = ["GLBT Historical Society", "https://www.glbthistory.org/"];
const folsom = ["Folsom Street", "https://www.folsomstreet.org/"];
const tom = ["Tom of Finland Foundation", "https://www.tomoffinland.org/"];
const lesbian = ["Lesbian Herstory Archives", "https://lesbianherstoryarchives.org/"];

const museumEntrance = {
  src: "/history-media/museum-entrance.jpg",
  alt: "Entrance to the Leather Archives & Museum in Chicago",
  credit: "Museum entrance by Skvader via Wikimedia Commons",
  source: "https://commons.wikimedia.org/wiki/File:Leather_Archives_%26_Museum_entrance.jpg",
  license: "CC BY-SA 4.0",
  licenseUrl: "https://creativecommons.org/licenses/by-sa/4.0/",
};
const museumReadingRoom = {
  ...museumEntrance,
  src: "/history-media/museum-reading-room.jpg",
  alt: "Tables and archival material in the Leather Archives & Museum reading room",
  credit: "Museum reading room by Skvader via Wikimedia Commons",
  source: "https://commons.wikimedia.org/wiki/File:Leather_Archives_%26_Museum_reading_room.jpg",
};

export const historyStories = [
  {
    image: museumEntrance,
    id: "leather-archives", date: "2026-12-19", publishedAt: "2026-12-19T00:00:00Z", title: "Who keeps the leather community’s history?",
    paragraphs: [
      "A club patch looks like a small thing until it’s the only surviving record of a group. The Leather Archives & Museum in Chicago collects this kind of material alongside publications, artwork, and personal papers. Together, these objects show how leather and kink communities organized and represented themselves.",
      "An archive changes what someone can learn about the past. A poster can tell you where an event took place. A newsletter can show what people discussed between events. Personal papers can reveal parts of community life that never made it into the mainstream press.",
    ], sources: [leather],
  },
  {
    id: "folsom-street", date: "2026-12-19", publishedAt: "2026-12-19T08:00:00Z", title: "Folsom Street and the value of public space",
    paragraphs: [
      "San Francisco’s Folsom Street Fair began in 1984 in the South of Market neighborhood. Its history is closely tied to the neighborhoods, venues, and communities that made leather culture visible in the city.",
      "The street is part of the story. A place where people can meet openly gives a community room to gather and lets newcomers see themselves as part of something larger. Event records can also show how those gathering places changed over time.",
    ], sources: [folsom, glbt],
  },
  {
    id: "tom-of-finland", date: "2026-12-19", publishedAt: "2026-12-19T16:00:00Z", title: "How Tom of Finland’s drawings traveled",
    paragraphs: [
      "Touko Laaksonen, better known as Tom of Finland, became known for drawings of men in boots, uniforms, and leather. His work reached American readers through physique magazines, which gave his drawings a way to circulate among people who might never meet each other.",
      "A drawing can carry a recognizable style across borders and generations. The Tom of Finland Foundation preserves his work and provides a starting point for tracing how the art was made, collected, and remembered.",
    ], sources: [tom],
  },
  {
    id: "club-newsletters", date: "2026-12-20", publishedAt: "2026-12-20T00:00:00Z", title: "What leather club newsletters can tell us",
    paragraphs: [
      "Newsletters, event flyers, and programs preserve a side of leather history that photographs alone can miss. The date on a flyer, the language of an invitation, or a small notice about a meeting can help reconstruct how people stayed in touch.",
      "These records are also partial. A publication shows what its editors chose to circulate. Read alongside personal papers or other clubs’ records, it can help reveal which experiences were widely recorded and which still need to be sought out.",
    ], sources: [leather, glbt],
  },
  {
    id: "lesbian-collections", date: "2026-12-20", publishedAt: "2026-12-20T08:00:00Z", title: "Finding lesbian kink history in community collections",
    paragraphs: [
      "The Lesbian Herstory Archives in Brooklyn collects records of lesbian lives and communities. For readers looking for lesbian kink history, broad community collections can be useful alongside specialized leather archives. Groups and debates often appear in publications, event notices, and correspondence.",
      "Search terms matter. A group name or the title of a publication may find more than the broad terms people use today. Looking across collections also helps readers see how the same debates were recorded by different people.",
    ], sources: [lesbian, leather],
  },
  {
    image: museumReadingRoom,
    id: "reading-leather", date: "2026-12-20", publishedAt: "2026-12-20T16:00:00Z", title: "Reading a piece of leather history",
    paragraphs: [
      "A jacket in a collection can be a record of the person who wore it, the groups they belonged to, or the occasions when they wore it. Patches, wear, and repairs are visible clues. A donor’s description or photograph can add the context the object alone can’t supply.",
      "The same object can mean different things in different settings. Archive descriptions are a good place to look for the context that survives and to see where the record leaves questions open.",
    ], sources: [leather],
  },
  {
    id: "voices-in-archives", date: "2026-12-21", publishedAt: "2026-12-21T00:00:00Z", title: "Why first-person accounts matter",
    paragraphs: [
      "Official records rarely describe what it felt like to walk into a club or find a community for the first time. Oral histories and personal papers can preserve those experiences in the words of the people who lived them.",
      "Memory is personal, and two accounts of the same place may emphasize different details. Read together, interviews, photographs, and event records can show how queer social worlds looked from several points of view.",
    ], sources: [glbt, leather],
  },
];

export function publishedHistory(stories, now = new Date()) {
  const publishTime = (story) => story.publishedAt || story.date + "T00:00:00Z";
  const currentTime = now.getTime();
  return stories.filter((story) => Date.parse(publishTime(story)) <= currentTime)
    .sort((a, b) => Date.parse(publishTime(b)) - Date.parse(publishTime(a)));
}
