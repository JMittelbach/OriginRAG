import {closeHistory} from './editor.mjs';

const formattingMarks = new Set(['bold', 'italic', 'underline', 'strike', 'subscript', 'superscript', 'textStyle', 'highlight']);
const paragraphAttrs = ['textAlign', 'lineHeight', 'spaceBefore', 'spaceAfter', 'indent', 'indentLeft', 'indentRight', 'firstLineIndent'];

export function clearTextFormatting(editor) {
  const {selection, schema, tr} = editor.state;
  const names = new Set([...formattingMarks, 'code']);
  if (selection.empty) {
    tr.setStoredMarks((editor.state.storedMarks || selection.$from.marks()).filter(mark => !names.has(mark.type.name)));
    editor.view.dispatch(tr);
  } else {
    for (const range of selection.ranges) {
      for (const name of names) if (schema.marks[name]) tr.removeMark(range.$from.pos, range.$to.pos, schema.marks[name]);
    }
    if (tr.docChanged) {
      editor.view.dispatch(closeHistory(tr));
      editor.view.dispatch(closeHistory(editor.state.tr));
    }
  }
  editor.view.focus();
}

export function changeTextCase(editor, mode) {
  if (!['upper', 'lower', 'sentence', 'words', 'toggle'].includes(mode)) return false;
  const {doc, selection, schema, tr} = editor.state;
  if (selection.empty || selection.node) return false;
  const edits = [];
  for (const range of selection.ranges) doc.nodesBetween(range.$from.pos, range.$to.pos, (node, pos) => {
    if (!node.isTextblock) return;
    const parts = [];
    let text = '';
    node.forEach((child, offset) => {
      const from = Math.max(pos + 1 + offset, range.$from.pos);
      const to = Math.min(pos + 1 + offset + child.nodeSize, range.$to.pos);
      if (to <= from) return;
      if (child.isText) {
        const value = child.text.slice(from - pos - 1 - offset, to - pos - 1 - offset);
        parts.push({from, to, text: value, offset: text.length, marks: child.marks});
        text += value;
      } else text += child.type.name === 'hardBreak' ? '\n' : '\ufffc';
    });
    const capitals = new Set();
    if (mode === 'words' || mode === 'sentence') {
      for (const segment of new Intl.Segmenter('en', {granularity: mode === 'words' ? 'word' : 'sentence'}).segment(text)) {
        if (mode === 'words' && !segment.isWordLike) continue;
        const first = segment.segment.search(/\p{L}/u);
        if (first >= 0) capitals.add(segment.index + first);
      }
    }
    const transformed = new Map(), lower = text.toLowerCase(), upper = text.toUpperCase();
    let offset = 0, lowOffset = 0, upOffset = 0;
    for (const char of text) {
      const lowSize = char.toLowerCase().length, upSize = char.toUpperCase().length;
      const low = lower.slice(lowOffset, lowOffset + lowSize), up = upper.slice(upOffset, upOffset + upSize);
      transformed.set(offset, mode === 'upper' || capitals.has(offset) ? up
        : mode === 'toggle' ? (char === up ? low : up) : low);
      offset += char.length; lowOffset += lowSize; upOffset += upSize;
    }
    for (const part of parts) {
      let converted = '', i = part.offset;
      for (const char of part.text) { converted += transformed.get(i) ?? char; i += char.length; }
      if (converted !== part.text) edits.push({...part, converted});
    }
    return false;
  });
  for (const edit of edits.sort((a, b) => b.from - a.from)) tr.replaceWith(edit.from, edit.to, schema.text(edit.converted, edit.marks));
  if (tr.docChanged) {
    editor.view.dispatch(closeHistory(tr));
    editor.view.dispatch(closeHistory(editor.state.tr));
  }
  editor.view.focus();
  return tr.docChanged;
}

export function captureFormatting(editor) {
  const {selection, storedMarks} = editor.state;
  let source = storedMarks || selection.$from.marks(), paragraph = selection.$from.parent, found = false;
  if (!selection.empty) editor.state.doc.nodesBetween(selection.from, selection.to, node => {
    if (found) return false;
    if (['paragraph', 'heading'].includes(node.type.name)) paragraph = node;
    if (node.isText) { source = node.marks; found = true; }
  });
  return {marks: source.filter(mark => formattingMarks.has(mark.type.name)).map(mark => mark.toJSON()),
    paragraph: ['paragraph', 'heading'].includes(paragraph.type.name)
      ? Object.fromEntries(paragraphAttrs.map(key => [key, paragraph.attrs[key]])) : null};
}

export function applyFormatting(editor, format) {
  const {selection, schema, tr} = editor.state;
  if (!format || selection.empty) return false;
  for (const range of selection.ranges) {
    const from = range.$from.pos, to = range.$to.pos;
    for (const name of formattingMarks) if (schema.marks[name]) tr.removeMark(from, to, schema.marks[name]);
    for (const mark of format.marks) tr.addMark(from, to, schema.markFromJSON(mark));
    if (format.paragraph) tr.doc.nodesBetween(from, to, (node, pos) => {
      if (['paragraph', 'heading'].includes(node.type.name)) tr.setNodeMarkup(pos, undefined, {...node.attrs, ...format.paragraph});
    });
  }
  editor.view.dispatch(closeHistory(tr));
  editor.view.dispatch(closeHistory(editor.state.tr));
  return true;
}

export function fontSizePoints(editor) {
  const value = editor.getAttributes('textStyle').fontSize || '11pt';
  return Math.round((parseFloat(value) || 11) * (value.endsWith('px') ? 0.75 : 1) * 100) / 100;
}

export function applyFontSize(editor, value) {
  const size = Number(value);
  if (!String(value).trim() || !Number.isFinite(size) || size < 6 || size > 96) throw new Error('Choose a font size from 6 to 96 points.');
  const applied = editor.chain().setFontSize(`${Math.round(size * 100) / 100}pt`).run();
  editor.view.focus();
  return applied;
}
