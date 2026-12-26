// The capture check's verdict on a phone: what is wrong in plain words, and where the pictures were taken
// from, seen from above. The rules and the words are the server's (capture.py); this draws them.
//
//   verdictHtml(verdict, big)   what Progress shows for "gap" and "again"; big(act, text, look): a button
//   ring(verdict)               the drawing: a dot per picture around the object, the missing part marked

const esc = (t) => String(t ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const CX = 130, CY = 112, R = 80;
// The first picture is at the bottom, where you stood when you started: left and right are as you saw them.
const at = (deg, r = R) => { const t = (deg - 90) * Math.PI / 180; return [CX + r * Math.cos(t), CY - r * Math.sin(t)].map((v) => Math.round(v * 10) / 10); };

export function ring(v) {
  const cams = v.cams || [], g = v.gap;
  const dots = cams.map((c) => { const [x, y] = at(c.a, R * Math.min(1.25, Math.max(0.6, c.r))); return `<circle cx="${x}" cy="${y}" r="4.5" fill="var(${c.seen ? '--accent' : '--warn'})" ${c.seen ? '' : 'fill-opacity=".55"'}/>`; }).join('');
  let gap = '';
  if (g) {
    const size = (g.to - g.from + 360) % 360 || 360, pad = Math.min(8, size / 6), [x0, y0] = at(g.from + pad, R + 14), [x1, y1] = at(g.to - pad, R + 14);
    const mid = g.from + size / 2, side = Math.cos((mid - 90) * Math.PI / 180), [tx, ty] = at(mid, R + 24 + 6 * (1 - Math.abs(side)));
    gap = `<path d="M${x0} ${y0}A${R + 14} ${R + 14} 0 ${size - 2 * pad > 180 ? 1 : 0} 0 ${x1} ${y1}" fill="none" stroke="var(--warn)" stroke-width="5" stroke-dasharray="1 10" stroke-linecap="round"/>
      <text x="${Math.min(232, Math.max(28, tx))}" y="${ty + 5}" text-anchor="${side > 0.2 ? 'start' : side < -0.2 ? 'end' : 'middle'}" fill="var(--warn)" font-size="14">missing</text>`;
  }
  const away = cams.some((c) => !c.seen) ? '<p class="muted">Orange dots: pictures without the object in them.</p>' : '';
  return `<svg class="mp-ring" viewBox="-30 0 320 232" role="img" aria-label="Where you filmed from, seen from above${g ? ': a part is missing' : ''}"><circle cx="${CX}" cy="${CY}" r="24" fill="var(--panel2)"/>
    <text x="${CX}" y="${CY + 5}" text-anchor="middle" fill="var(--text)" font-size="13">object</text>${dots}${gap}<text x="${CX}" y="${CY + R + 36}" text-anchor="middle" fill="var(--muted)" font-size="13">you started here</text></svg>${away}`;
}

export function verdictHtml(v, big) {
  const again = v.verdict === 'again';
  return `<h2 class="${again ? 'bad' : 'warn'}">${esc(v.title)}</h2><p>${esc(v.text)}</p>${v.cams?.length ? `<div class="mp-box">${ring(v)}</div>` : ''}
    ${v.tip ? `<div class="mp-note-box">${esc(v.tip)}</div>` : ''}${v.reason === 'side'
    ? big('fill', 'Film just this side', { kind: 'main', ico: 'video' }) + big('refilm', 'Film all of it again')
    : big('refilm', 'Film again', { kind: 'main', ico: 'video' })}
    ${v.turned ? big('turned', 'The object turned, not me') : ''}
    ${again && v.pictures ? big('photos', 'Look at the pictures') : ''}${v.buildable ? big('build', 'Build it anyway') : ''}`;
}
