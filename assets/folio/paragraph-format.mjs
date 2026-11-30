import {closeHistory, selectedParagraphs} from './editor.mjs';

export function paragraphValues(attrs) {
  return {
    spaceBefore: attrs.spaceBefore ?? 0, spaceAfter: attrs.spaceAfter ?? 8,
    lineHeight: Number(attrs.lineHeight ?? 1.5), textAlign: attrs.textAlign ?? 'left',
    indentLeft: attrs.indentLeft ?? (attrs.indent || 0) * 36,
    indentRight: attrs.indentRight ?? 0, firstLineIndent: attrs.firstLineIndent ?? 0,
  };
}

export function applyParagraphAttributes(editor, attrs) {
  const tr = editor.state.tr;
  for (const {node, pos} of selectedParagraphs(editor.state)) {
    const existing = paragraphValues(node.attrs);
    if (Object.entries(attrs).some(([key, value]) => existing[key] !== value)) {
      tr.setNodeMarkup(pos, undefined, {...node.attrs, ...attrs});
    }
  }
  if (!tr.docChanged) return false;
  editor.view.dispatch(closeHistory(tr));
  editor.view.dispatch(closeHistory(editor.state.tr));
  return true;
}
