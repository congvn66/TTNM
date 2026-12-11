// Controlled Markdown for answers. Text stays escaped React content; no HTML runs.
const BULLET = /^[-*•+]\s+(.*)$/;
const NUMBERED = /^\d+[.)]\s+(.*)$/;
const HEADING = /^#{1,6}\s+(.*)$/;

function tableCells(raw) {
  const text = raw.trim(), cells = []; let value = "", code = false;
  for (let index=0; index<text.length; index+=1) {
    const character = text[index];
    if (character === "\\" && text[index+1] === "|") { value += "|"; index+=1; continue; }
    if (character === "`") code = !code;
    if (character === "|" && !code) { cells.push(value.trim()); value=""; } else value+=character;
  }
  cells.push(value.trim());
  if (text.startsWith("|")) cells.shift();
  if (text.endsWith("|") && !text.endsWith("\\|")) cells.pop();
  return cells;
}

export function answerBlocks(text) {
  const blocks = [], lines = String(text ?? "").split(/\r?\n/); let current = null;
  for (let index=0; index<lines.length; index+=1) {
    const line = lines[index].trim();
    if (!line) { current = null; continue; }
    if (/^```/.test(line)) {
      const content=[];
      while (index+1<lines.length && !/^```/.test(lines[index+1].trim())) content.push(lines[++index]);
      if (index+1<lines.length) index+=1;
      blocks.push({type:"code",lines:content});current=null;continue;
    }
    const headers = tableCells(line), separator = tableCells(lines[index+1] ?? "");
    if (line.includes("|") && headers.length && separator.length === headers.length && separator.every(cell => /^:?-{3,}:?$/.test(cell))) {
      const rows=[];index+=1;
      while (index+1<lines.length && lines[index+1].trim() && lines[index+1].includes("|")) {
        const cells=tableCells(lines[++index]);
        // Preserve malformed extra text in the last cell instead of dropping source data.
        const row=cells.slice(0,headers.length);
        if (cells.length>headers.length) row[headers.length-1]=cells.slice(headers.length-1).join(" | ");
        while (row.length<headers.length) row.push("");
        rows.push(row);
      }
      blocks.push({type:"table",headers,rows,align:separator.map(cell=>cell.startsWith(":")&&cell.endsWith(":")?"center":cell.endsWith(":")?"right":"left")});
      current=null;continue;
    }
    const bullet=line.match(BULLET), numbered=!bullet&&line.match(NUMBERED);
    const type=bullet?"ul":numbered?"ol":"p";
    const content=bullet?.[1]??numbered?.[1]??line.replace(HEADING,"**$1**");
    if(current?.type!==type){current={type,lines:[]};blocks.push(current);}
    current.lines.push(content);
  }
  return blocks;
}

export function AnswerInline({text}) {
  return String(text).split(/(`[^`]+`|\*\*[^*]+\*\*)/g).map((part,index)=>{
    if(/^`[^`]+`$/.test(part))return <code key={index}>{part.slice(1,-1)}</code>;
    return /^\*\*[^*]+\*\*$/.test(part)?<strong key={index}>{part.slice(2,-2)}</strong>:part;
  });
}

export function AnswerTable({block,renderInline=(text)=><AnswerInline text={text}/>}) {
  return <div className="rd-answer-table-scroll" role="region" aria-label="Bảng trong câu trả lời" tabIndex={0}>
    <table className="rd-answer-table" aria-label={block.headers.join(", ").slice(0,160)}>
      <thead><tr>{block.headers.map((cell,index)=><th key={index} scope="col" style={{textAlign:block.align[index]}}>{renderInline(cell)}</th>)}</tr></thead>
      <tbody>{block.rows.map((row,index)=><tr key={index}>{row.map((cell,column)=><td key={column} style={{textAlign:block.align[column]}}>{renderInline(cell)}</td>)}</tr>)}</tbody>
    </table>
  </div>;
}

export function AnswerText({text}) {
  return answerBlocks(text).map((block,index)=>{
    if(block.type==="table")return <AnswerTable key={index} block={block}/>;
    if(block.type==="code")return <pre key={index} className="rd-answer-code"><code>{block.lines.join("\n")}</code></pre>;
    if(block.type==="p")return <p key={index} className={index===0?"answer-lead":"answer-paragraph"}>{block.lines.map((line,lineIndex)=><span key={lineIndex}>{lineIndex>0&&<br/>}<AnswerInline text={line}/></span>)}</p>;
    const List=block.type;
    return <List key={index} className="answer-list">{block.lines.map((line,lineIndex)=><li key={lineIndex}><AnswerInline text={line}/></li>)}</List>;
  });
}
