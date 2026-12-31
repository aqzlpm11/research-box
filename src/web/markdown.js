// Match a complete disclosure before Marked consumes it as a raw HTML block.
// Only the boolean open state survives. Both parts go through our Markdown renderer.
const disclosureHead=/^ {0,3}<details(\s+open(?:\s*=\s*(?:"(?:open)?"|'(?:open)?'|open))?)?\s*>\s*<summary\s*>([\s\S]*?)<\/summary\s*>/i;
const markdownReader=new marked.Marked({extensions:[{
  name:'disclosure',level:'block',
  tokenizer(source){
    const head=disclosureHead.exec(source);
    if(!head)return;
    const bodyStart=head[0].length;
    const tags=/^ {0,3}(\x60{3,}|~{3,})[^\n]*\n[\s\S]*?^ {0,3}\1[\x60~]*[ \t]*$|(\x60+)[^\n]*?\2|<\/?details(?:\s+[^<>]*)?>/gim;
    tags.lastIndex=bodyStart;
    let depth=1,match;
    while((match=tags.exec(source))){
      if(match[1]||match[2]||source[match.index-1]==='\\')continue;
      if(match[0][1]!=='/'){depth++;continue}
      if(--depth)continue;
      const body=source.slice(bodyStart,match.index).replace(/^[ \t]*\n/,'');
      return {type:'disclosure',raw:source.slice(0,tags.lastIndex),open:!!head[1],
        heading:this.lexer.inline(head[2].trim()),tokens:this.lexer.blockTokens(body,[])};
    }
  }
}]});
// Keep indices on rendered blocks, never insert comparison text into an article.
function markdownPlan(source,omitTitle){
  const tokens=markdownReader.lexer(source);
  if(omitTitle&&tokens[0]?.type==='heading'&&tokens[0].depth===1)tokens.shift();
  const blocks=[],indices=new Map();
  function track(t,raw){
    indices.set(t,blocks.length);
    blocks.push(raw.trimEnd());
  }
  function visit(t){
    if(t.type==='list'){
      for(const item of t.items)track(item,item.raw);
    }else if(t.type==='disclosure'){
      track(t,t.raw.match(disclosureHead)[0]);
      t.tokens.forEach(visit);
    }else if(t.type!=='space')track(t,t.raw);
  }
  tokens.forEach(visit);
  return {tokens,blocks,indices};
}
function renderMarkdown(source,from,omitTitle=false,doc=null){
  let indices;
  function blockTag(t){
    return indices?.has(t)?' data-read-block="'+indices.get(t)+'"':'';
  }
  function render(tokens,linked=false){
    return tokens.map(t=>{
      const inner=()=>render(t.tokens||[],linked);
      const literal=()=>esc(t.text??t.raw);
      switch(t.type){
        case 'space': case 'def': return '';
        case 'disclosure':
          return '<details'+blockTag(t)+(t.open?' open':'')+'><summary>'+render(t.heading)+'</summary>'+inner()+'</details>';
        case 'heading': return '<h'+t.depth+blockTag(t)+'>'+inner()+'</h'+t.depth+'>';
        case 'paragraph': return '<p'+blockTag(t)+'>'+inner()+'</p>';
        case 'blockquote': return '<blockquote'+blockTag(t)+'>'+inner()+'</blockquote>';
        case 'hr': return '<hr'+blockTag(t)+'>';
        case 'br': return '<br>';
        case 'code': return '<pre'+blockTag(t)+'><code>'+literal()+'</code></pre>';
        case 'codespan': return '<code>'+literal()+'</code>';
        case 'strong': case 'em': case 'del': return '<'+t.type+'>'+inner()+'</'+t.type+'>';
        case 'list': {
          const tag=t.ordered?'ol':'ul';
          return '<'+tag+'>'+t.items.map(i=>'<li'+blockTag(i)+'>'+render(i.tokens,linked)+'</li>').join('')+'</'+tag+'>';
        }
        case 'table': {
          const row=(cells,tag)=>'<tr>'+cells.map((cell,i)=>{
            const align=t.align[i];
            const attr=align==='left'||align==='right' ? ' class="align-'+align+'"' : '';
            return '<'+tag+attr+'>'+render(cell.tokens,linked)+'</'+tag+'>';
          }).join('')+'</tr>';
          return '<div class="table-scroll"'+blockTag(t)+'><table class="compact"><thead>'+row(t.header,'th')+
            '</thead><tbody>'+t.rows.map(cells=>row(cells,'td')).join('')+'</tbody></table></div>';
        }
        case 'image': return doc?.comparison?'':illustration(t,doc);
        case 'link': {
          // Marked also emits link tokens for bare URLs, email and angle autolinks.
          if(!t.raw.startsWith('['))return esc(t.raw);
          if(t.tokens.some(child=>child.type==='image'))return render(t.tokens,true);
          const name=render(t.tokens,true);
          if(linked||!/^https?:\/\//i.test(t.href))return name;
          return '<a target="_blank" rel="noopener noreferrer" href="'+esc(t.href)+'">'+name+'</a>';
        }
        case 'text':
          if(t.tokens)return inner();
          return linked?literal():literal().replace(ids,(whole,key)=>links[key]?ref(key,{from}):whole);
        default: return esc(t.raw);
      }
    }).join('');
  }
  try{
    const plan=markdownPlan(source,omitTitle);
    if(typeof online!=='undefined'&&online&&doc?.id?.startsWith('E'))indices=plan.indices;
    return render(plan.tokens);
  }catch{
    return '<pre>'+esc(source)+'</pre>';
  }
}
