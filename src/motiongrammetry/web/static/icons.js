// The app's icons: Tabler Icons (MIT), vendored in vendor/tabler-icons/ with only the icons used;
// its README says which version they come from and how to add one (copy the SVG, add its name here).
//
//   import { icon } from '/icons.js';
//   button.innerHTML = icon('eye');
//
// icon(name) returns the icon as inline SVG markup: 1em square (CSS can set another size) and drawn
// in currentColor, so it takes the text's size and colour; hidden from screen readers (the button
// that holds it carries the label).

const NAMES = ['eye', 'help-circle', 'clock-exclamation', 'player-skip-back', 'player-track-prev', 'player-play', 'player-pause',
  'player-track-next', 'player-skip-forward', 'rotate-3d', 'ruler-measure', 'cube'];

// The app's icon without its tile: app-icon.svg, cut to the cube.
export const MARK = `<svg class="mark" viewBox="100 86 312 318" aria-hidden="true">
  <path fill="#5aa9ff" d="M256.0 94.0L403.2 179.0L256.0 264.0L108.8 179.0Z"/>
  <path fill="#eef2fa" d="M108.8 195.0L256.0 280.0L256.0 354.8L161.8 300.4L161.8 395.6L108.8 365.0Z"/>
  <path fill="#a9b6cc" d="M403.2 195.0L256.0 280.0L256.0 354.8L350.2 300.4L350.2 395.6L403.2 365.0Z"/></svg>`;

const svgs = {};

/** Get more icons, for what not every page load needs (phone.js): then icon() has them. */
export async function loadIcons(names) {
  await Promise.all(names.filter((name) => !(name in svgs)).map(async (name) => {
    try {
      const r = await fetch(`/vendor/tabler-icons/${name}.svg`);
      svgs[name] = r.ok ? await r.text() : '';
    } catch { svgs[name] = ''; }  // no icon rather than no page
  }));
}
await loadIcons(NAMES);

export function icon(name) {
  const svg = svgs[name];
  if (svg === undefined) { console.warn(`icon '${name}' is not vendored: see vendor/tabler-icons/README.md`); return ''; }
  return svg.trim().replace(/\s+(width|height|class)="[^"]*"/g, '').replace(/\s*\n\s*/g, ' ')
    .replace('<svg', `<svg class="icon icon-${name}" width="1em" height="1em" aria-hidden="true" focusable="false"`);
}
