function usagePath(url) {
  if (!url) return null;
  const {origin, pathname} = new URL(url);
  if (origin !== "https://gemini.google.com" || !/^\/(?:u\/\d+\/)?usage\/?$/.test(pathname)) return null;
  return pathname.replace(/\/$/, "");
}
