import { PartyPopper, Heart, Clover, Sparkles, Star, Ghost, Leaf, Snowflake, Flag, Sun, Umbrella, Flower2 } from "lucide-react";

export const HOLIDAYS = {
  new_year: { greeting: "Happy New Year from KinkVault", label: "New Year", icons: [Sparkles, PartyPopper, Star], colors: ["#FFD700", "#00E5FF", "#FF2A5F", "#FFFFFF"], motion: "twinkle" },
  valentines: { greeting: "Happy Valentine's Day — love loud, love queer", label: "Valentine's Day", icons: [Heart], colors: ["#FF2A5F", "#FF6B9A", "#FFB3C8"], motion: "rise" },
  st_patricks: { greeting: "Happy St. Patrick's Day", label: "St. Patrick's Day", icons: [Clover], colors: ["#31A24C", "#7CFC9A", "#FFD700"], motion: "fall" },
  pride: { greeting: "Happy Pride — our history, preserved with pride", label: "Pride Month", icons: [Heart, Star, Flag], colors: ["#E40303", "#FF8C00", "#FFED00", "#008026", "#004DFF", "#750787"], motion: "rise", rainbow: true },
  july4: { greeting: "Happy Fourth of July", label: "Fourth of July", icons: [Star, Sparkles], colors: ["#FF2A5F", "#FFFFFF", "#0066FF"], motion: "twinkle" },
  halloween: { greeting: "Happy Halloween — dress up, get tied up", label: "Halloween", icons: [Ghost, Star], colors: ["#FF7A00", "#B266FF", "#E5E5E5"], motion: "float" },
  thanksgiving: { greeting: "Happy Thanksgiving — thankful for our community", label: "Thanksgiving", icons: [Leaf], colors: ["#D2691E", "#FF8C00", "#B22222", "#DAA520"], motion: "fall" },
  winter: { greeting: "Stay warm out there — winter on the archive", label: "Winter (snow drifts)", icons: [Snowflake], colors: ["#FFFFFF", "#BFEFFF"], motion: "fall" },
  spring: { greeting: "Spring is here — fresh finds on the archive", label: "Spring (petals)", icons: [Flower2], colors: ["#FFB3C8", "#FFFFFF", "#FF8FB8"], motion: "fall" },
  summer: { greeting: "Summer on the archive — sun, sand & skin", label: "Summer (sand & umbrellas)", icons: [Sun, Umbrella], colors: ["#FFD700", "#FF8C00", "#FF2A5F"], motion: "float" },
  christmas: { greeting: "Merry Christmas & happy holidays", label: "Christmas", icons: [Snowflake, Star], colors: ["#FFFFFF", "#BFEFFF", "#FF2A5F", "#31A24C"], motion: "fall" },
};

// [holiday, startMonth, startDay, endMonth, endDay] (months 1-12)
const RANGES = [
  ["new_year", 12, 31, 12, 31], ["new_year", 1, 1, 1, 2], ["valentines", 2, 7, 2, 14], ["st_patricks", 3, 12, 3, 17],
  ["pride", 6, 1, 6, 30], ["july4", 7, 1, 7, 5], ["halloween", 10, 15, 10, 31], ["thanksgiving", 11, 18, 11, 30],
  ["christmas", 12, 10, 12, 30], ["winter", 1, 3, 2, 6], ["winter", 2, 15, 3, 11], ["spring", 3, 18, 5, 31],
  ["summer", 7, 6, 9, 15], ["thanksgiving", 9, 16, 10, 14], ["thanksgiving", 11, 1, 11, 17], ["winter", 12, 1, 12, 9],
];

export const holidayForDate = (d = new Date()) => {
  const v = (d.getMonth() + 1) * 100 + d.getDate();
  const hit = RANGES.find(([, sm, sd, em, ed]) => v >= sm * 100 + sd && v <= em * 100 + ed);
  return hit ? hit[0] : null;
};

export const hexToRgb = (hex) => {
  const n = parseInt((hex || "#00E5FF").slice(1), 16);
  return `${(n >> 16) & 255} ${(n >> 8) & 255} ${n & 255}`;
};
