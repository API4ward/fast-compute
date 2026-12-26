// Redoc computes shades from its colors, so it needs values, not var(): read them from theme.css.
function redocOptions() {
  const css = getComputedStyle(document.documentElement), v = (name) => css.getPropertyValue("--" + name).trim();
  const font = { fontFamily: v("font") };
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => location.reload());
  return { theme: {
    colors: { primary: { main: v("accent") }, success: { main: v("good") }, warning: { main: v("amber") }, error: { main: v("bad") },
      text: { primary: v("ink"), secondary: v("soft") }, border: { dark: v("line"), light: v("line") },
      responses: { success: { color: v("good"), backgroundColor: v("tint") }, error: { color: v("bad"), backgroundColor: v("tint") },
        redirect: { color: v("warn"), backgroundColor: v("tint") }, info: { color: v("accent"), backgroundColor: v("tint") } } },
    schema: { nestedBackground: v("page"), linesColor: v("axis"), typeNameColor: v("soft"), typeTitleColor: v("soft") },
    typography: { ...font, headings: { ...font, fontWeight: "700" }, links: { color: v("accent"), visited: v("accent"), hover: v("accent") },
      code: { fontFamily: v("mono"), color: v("ink"), backgroundColor: v("tint") } },
    sidebar: { backgroundColor: v("card"), textColor: v("ink"), activeTextColor: v("accent") },
    rightPanel: { backgroundColor: v("term"), textColor: v("term-ink") },
  } };
}
