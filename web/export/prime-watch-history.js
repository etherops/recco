(async () => {
  const rows = [];
  const take = (o) => (o?.widgets || [])
    .filter((w) => w?.widgetType === 'watch-history')
    .forEach((w) => (w?.content?.content?.titles || []).forEach((d) => (d.titles || []).forEach((t) => {
      const kids = t.children?.length ? t.children : [null];
      kids.forEach((k) => rows.push([
        new Date(k?.time ?? t.time).toISOString().slice(0, 10),
        k ? 'Series' : 'Movie',
        t.title?.text,
        k?.title?.text || '',
      ]));
    })));
  document.querySelectorAll('script[type="text/template"]').forEach((s) => {
    try { take(JSON.parse(s.textContent).props); } catch {}
  });
  const f = window.fetch;
  window.fetch = async (...a) => {
    const r = await f(...a);
    r.clone().json().then(take).catch(() => {});
    return r;
  };
  await new Promise((done) => {
    const i = setInterval(() => {
      if (!document.querySelector('div[data-automation-id=activity-history-items] > div > noscript')) {
        clearInterval(i);
        done();
      }
      window.scrollTo(0, document.body.scrollHeight);
    }, 100);
  });
  await new Promise((r) => setTimeout(r, 1500));
  const csv = rows
    .map((r) => r.map((v) => '"' + String(v ?? '').replaceAll('"', '""') + '"').join(','))
    .join('\n');
  const a = Object.assign(document.createElement('a'), {
    href: URL.createObjectURL(new Blob([csv], { type: 'text/csv' })),
    download: 'watch-history-export.csv',
  });
  document.body.append(a);
  a.click();
  a.remove();
  console.log('Exported ' + rows.length + ' rows');
})();
