import { forwardRef, useId, useRef } from "react";
import { Icon } from "./Icon.jsx";

export const MAX_QUESTION_LENGTH = 2000;

export const AskBox = forwardRef(function AskBox({ value, onChange, onSubmit, asking, disabled, note, onStop = null, suggestions = [], suggestionsLabel = "" }, ref) {
  const helpId = useId();
  const errorId = useId();
  const length = Array.from(value.trim()).length;
  const tooLong = length > MAX_QUESTION_LENGTH;
  const send = (text) => { if (!asking && !disabled && text.trim() && Array.from(text.trim()).length <= MAX_QUESTION_LENGTH) onSubmit(text); };
  const submit = (event) => { event.preventDefault(); send(value); };
  // Enter pressed while a Vietnamese input method still holds the last word:
  // send after the word is committed, or the input method types it again into
  // the emptied box.
  const sendAfterComposition = useRef(false);
  return <form className="rd-ask" onSubmit={submit}>
    {suggestions.length > 0 && <div className="rd-asksugs" id="rd-asksugs" role="group" aria-labelledby="rd-asksugs-label"><span id="rd-asksugs-label">{suggestionsLabel}</span>{suggestions.map((question) => <button type="button" key={question} disabled={asking || disabled} onClick={() => send(question)}>{question}</button>)}</div>}
    <label htmlFor="rd-ask-input" className="rd-sr">Câu hỏi về báo cáo</label>
    <textarea id="rd-ask-input" ref={ref} rows={2} value={value} disabled={disabled} aria-invalid={tooLong || undefined} aria-describedby={`${helpId}${tooLong ? ` ${errorId}` : ""}`} placeholder="Hỏi về báo cáo này"
      onChange={(event) => onChange(event.target.value)}
      onKeyDown={(event) => {
        if (event.key !== "Enter" || event.shiftKey) return;
        event.preventDefault();
        if (event.nativeEvent.isComposing) sendAfterComposition.current = true;
        else send(event.currentTarget.value);
      }}
      onCompositionEnd={(event) => {
        if (!sendAfterComposition.current) return;
        sendAfterComposition.current = false;
        const text = event.currentTarget.value;
        setTimeout(() => send(text), 0);
      }} />
    {tooLong && <p id={errorId} className="rd-question-error" role="alert">Câu hỏi dài tối đa 2.000 ký tự. Hãy rút gọn trước khi gửi.</p>}
    <div className="rd-ask-row" id={helpId}>
      {note && <small>{note}</small>}
      {!note && <small className="rd-composer-hint">Enter để gửi · Shift + Enter xuống dòng</small>}
      {length >= 1800 && <small className={`rd-question-count${tooLong ? " invalid" : ""}`}>{length.toLocaleString("vi-VN")} / 2.000</small>}
      {onStop ? <button type="button" className="rd-button rd-stop-composer" aria-label="Dừng trả lời" title="Dừng trả lời" onClick={onStop}><Icon name="stop" size={16} /></button>
        : <button type="submit" className="rd-button primary rd-send" aria-label={asking ? "Đang gửi" : "Gửi"} title="Gửi" disabled={asking || disabled || tooLong || !value.trim()}>{asking ? <span className="rd-spinner small" aria-hidden="true" /> : <Icon name="send" size={16} />}</button>}
    </div>
  </form>;
});
