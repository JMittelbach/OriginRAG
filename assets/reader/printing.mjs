export function paperPrinting({status}) {
  const control = document.getElementById('printPDF');
  const paperId = new URLSearchParams(location.search).get('paper_id');
  const href = paperId && paperId.length <= 160
    ? '/api/library/pdf?' + new URLSearchParams({paper_id: paperId}) : '';
  if (!control) return {update() {}};

  const link = control.tagName === 'A' ? control : document.createElement('a');
  if (link !== control) {
    for (const {name, value} of control.attributes) {
      if (name !== 'type' && name !== 'disabled') link.setAttribute(name, value);
    }
    link.append(...control.childNodes);
    control.replaceWith(link);
  }
  link.target = '_blank';
  link.rel = 'noopener noreferrer';
  link.title = 'Open original PDF for printing (new tab; Ctrl/Cmd+P)';
  function update() {
    link.hidden = !href;
    if (href) link.href = href;
    else link.removeAttribute('href');
  }
  link.addEventListener('click', () => {
    status('In the PDF tab, choose Print or press Ctrl/Cmd+P. Your personal notes stay in this reader.');
  });
  document.addEventListener('keydown', event => {
    if (event.defaultPrevented || event.isComposing || event.altKey || event.shiftKey
        || !(event.ctrlKey || event.metaKey) || event.key.toLowerCase() !== 'p') return;
    event.preventDefault();
    if (event.repeat || document.querySelector('dialog[open]')) return;
    if (href) link.click();
    else status('Open a paper first to print its PDF.', true);
  });
  update();
  return {update};
}
