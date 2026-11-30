import {closeHistory, selectedParagraphs} from './editor.mjs';

export const QUICK_STYLES = [
  {id: 'normal', name: 'Normal', level: 0},
  {id: 'no-spacing', name: 'No Spacing', paragraph: {spaceBefore: 0, spaceAfter: 0, lineHeight: '1'}},
  {id: 'heading-1', name: 'Heading 1', level: 1},
  {id: 'heading-2', name: 'Heading 2', level: 2},
  {id: 'title', name: 'Title', text: {fontSize: '28pt', color: '#202020'}, paragraph: {spaceBefore: 0, spaceAfter: 12}},
  {id: 'subtitle', name: 'Subtitle', text: {fontSize: '16pt', color: '#666666'}, paragraph: {spaceBefore: 0, spaceAfter: 8}},
  {id: 'emphasis', name: 'Emphasis', mark: 'italic'},
  {id: 'strong', name: 'Strong', mark: 'bold'},
  {id: 'quote', name: 'Quote', text: {fontSize: '11pt', color: '#535353'}, paragraph: {indentLeft: 36, indentRight: 36, spaceBefore: 8, spaceAfter: 8}},
  {id: 'heading-3', name: 'Heading 3', level: 3},
  {id: 'heading-4', name: 'Heading 4', level: 4},
  {id: 'heading-5', name: 'Heading 5', level: 5},
  {id: 'heading-6', name: 'Heading 6', level: 6},
];

export function applyQuickStyle(editor, style) {
  if (!QUICK_STYLES.includes(style)) return false;
  if (style.mark) return editor.chain().focus().setMark(style.mark).run();
  if (style.level) return editor.chain().focus().setHeading({level: style.level}).run();
  const {tr, schema, selection} = editor.state;
  const blocks = selectedParagraphs(editor.state);
  for (const {node, pos} of blocks) {
    const normal = style.id === 'normal';
    const attrs = {...node.attrs, ...(normal
      ? {spaceBefore: null, spaceAfter: null, lineHeight: null, indent: 0, indentLeft: null, indentRight: null, firstLineIndent: null}
      : style.paragraph)};
    tr.setNodeMarkup(pos, schema.nodes.paragraph, attrs);
    if (!style.text && !normal) continue;
    node.descendants((child, offset) => {
      if (!child.isText) return;
      const previous = child.marks.find(mark => mark.type.name === 'textStyle')?.attrs || {};
      const text = {...previous, ...(normal ? {fontSize: null, color: null} : style.text)};
      const from = pos + 1 + offset, to = from + child.nodeSize;
      tr.removeMark(from, to, schema.marks.textStyle);
      if (Object.values(text).some(value => value != null)) tr.addMark(from, to, schema.marks.textStyle.create(text));
    });
  }
  if (selection.empty && blocks.length && (style.text || style.id === 'normal')) {
    const marks = editor.state.storedMarks || selection.$from.marks();
    const text = {...marks.find(mark => mark.type.name === 'textStyle')?.attrs,
      ...(style.text || {fontSize: null, color: null})};
    tr.setStoredMarks([...marks.filter(mark => mark.type.name !== 'textStyle'), schema.marks.textStyle.create(text)]);
  }
  const changed = !tr.doc.eq(editor.state.doc);
  if (changed) {
    editor.view.dispatch(closeHistory(tr));
    editor.view.dispatch(closeHistory(editor.state.tr));
  } else if (tr.storedMarksSet) {
    editor.view.dispatch(editor.state.tr.setStoredMarks(tr.storedMarks));
  }
  editor.view.focus();
  return changed;
}
