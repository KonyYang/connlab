// The server supplies complete, ordered formats. A figure space marks a
// missing reading even when the surrounding sentence contains other numbers.
export const gap='\u2007';
const numeric=/^[+−-]?\d*(?:[.,]\d*)?$/;

export function resultTemplates(formats?:string[]) {
  return [...new Set(formats?.filter(format=>format.includes(gap) && !!format.trim()))];
}

export function startReading(format:string,raw:string) {
  const start=format.indexOf(gap);
  const left=format.slice(0,start),right=format.slice(start+1);
  const inSlot=raw.startsWith(left) && raw.endsWith(right) && raw.length>=left.length+right.length;
  const input=inSlot?raw.slice(start,raw.length-right.length):raw;
  if (!input.trim()) return {text:''};
  // A pasted sentence or the beginning of free text replaces the preview.
  if (!numeric.test(input)) return {text:input};
  return {text:left+input+right,cursor:start+input.length};
}

// Restore the marker only where deleting a number left an actual hole.
// Editing the fixed text switches to ordinary free-form input.
export function restoreBlank(formats:string[],text:string,at:number) {
  const marked=text.slice(0,at)+gap+text.slice(at);
  for (const format of formats) {
    if (marked===format) return '';
    const [prefix,...parts]=format.split(gap);
    if (parts.length<2 || !marked.startsWith(prefix)) continue;
    let start=prefix.length;
    const matches=parts.every(part=>{
      const end=part?marked.indexOf(part,start):marked.length;
      if (end<start) return false;
      const reading=marked.slice(start,end);
      start=end+part.length;
      return !!reading && (reading===gap || numeric.test(reading));
    });
    if (matches && start===marked.length) return marked;
  }
}

export function selectBlank(area:HTMLTextAreaElement,backward=false,first=false) {
  const at=first?area.value.indexOf(gap):backward?
    (area.selectionStart?area.value.lastIndexOf(gap,area.selectionStart-1):-1):
    area.value.indexOf(gap,area.selectionEnd);
  if (at<0) return false;
  area.setSelectionRange(at,at+1);
  return true;
}
