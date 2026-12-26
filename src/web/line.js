  // Bias-corrected EMA. Reset across explicit gaps and compute before zooming.
  function smoothLine(points, weight) {
    if (!weight) return points;
    let sum = 0, mass = 0;
    return points.map(([x,y]) => {
      if (y === null) {
        sum = mass = 0;
        return [x,null];
      }
      sum = weight * sum + (1-weight) * y;
      mass = weight * mass + (1-weight);
      return [x,sum / mass];
    });
  }

  function lowerBound(points, x) {
    let lo = 0, hi = points.length;
    while (lo < hi) {
      const mid = (lo + hi) >>> 1;
      if (points[mid][0] < x) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  chartRenderers.set('line', function drawLine(host, data) {
    const colors = ['#007863','#b64a24','#6250ae','#986806','#2273ac','#a33d7b'];
    const patterns = [[],[7,3],[2,3],[9,3,2,3]];
    const axis = data.x || 'step';
    const metric = data.y || '值';
    let weight = data.smooth || 0;
    const series = Object.entries(data.series).map(([name, points], i) =>
      ({name, points, trend:smoothLine(points,weight), color:colors[i % colors.length], dash:patterns[i % patterns.length], visible:true}));
    const canvas = document.createElement('canvas');
    canvas.tabIndex = 0;
    canvas.setAttribute('aria-label', host.dataset.title + ' · 左右键取数，拖动缩放，Home 还原');
    const legend = document.createElement('span');
    legend.className = 'chart-legend';
    const readout = document.createElement('output');
    const plot = document.createElement('span');
    plot.className = 'chart-plot';
    readout.className = 'chart-tip';
    readout.hidden = true;
    const reset = button('↺', () => {zoom = null; render();});
    const download = document.createElement('a');
    download.download = host.dataset.path.split('/').pop();
    download.href = host.dataset.src;
    download.textContent = '↓';
    for (const [node,title] of [[reset,'还原全程'],[download,'下载数据']]) {
      node.title = title;
      node.setAttribute('aria-label',title);
      node.className = 'chart-action';
    }
    const label = document.createElement('strong');
    label.textContent = host.dataset.title;
    const head = document.createElement('span');
    head.className = 'chart-head';

    const controls = document.createElement('span');
    controls.className = 'chart-controls';
    const slider = document.createElement('input');
    const number = document.createElement('input');
    slider.type = 'range';
    number.type = 'number';
    for (const input of [slider,number]) {
      input.setAttribute('aria-label', input === slider ? '平滑' : '平滑系数');
      input.min = '0'; input.max = '0.99'; input.step = '0.01';
      input.value = weight;
    }
    const adjust = value => {
      weight = Math.max(0,Math.min(.99,value));
      slider.value = weight;
      number.value = weight;
      for (const line of series) line.trend = smoothLine(line.points,weight);
      render();
    };
    slider.oninput = () => adjust(slider.valueAsNumber);
    number.onchange = () => adjust(Number.isFinite(number.valueAsNumber) ? number.valueAsNumber : weight);
    number.onkeydown = e => {
      if (e.key === 'Enter') {e.preventDefault();number.blur();}
    };
    controls.append('平滑',slider,number);
    controls.title = '指数移动平均，系数越大越平滑。0 显示原始数据。';
    head.append(label,controls,reset,download);
    plot.append(canvas,readout);
    host.replaceChildren(head, legend, plot);
    const base = document.createElement('canvas');
    const ctx = canvas.getContext('2d');
    const left = 64, top = 26, bottom = 219;
    let width, right, zoom = null, selection = null, dragging = null, X, Y, invert;
    let steps = [], index = -1, y0, y1;
    let highlighted = null;
    function highlight(line) {
      if (highlighted === line) return;
      highlighted = line;
      drawLines();
    }
    for (const line of series) {
      const item = button(line.name, () => {
        line.visible = !line.visible;
        item.setAttribute('aria-pressed', String(line.visible));
        render();
      });
      const sample = document.createElement('span');
      sample.style.borderTop = '3px ' + (line.dash.length ? 'dashed ' : 'solid ') + line.color;
      item.prepend(sample);
      item.setAttribute('aria-pressed','true');
      item.onpointerenter = e => {
        if (e.pointerType !== 'touch') highlight(line);
      };
      item.onfocus = () => {
        if (item.matches(':focus-visible')) highlight(line);
      };
      item.onpointerleave = item.onblur = () => {
        if (highlighted === line) highlight(null);
      };
      legend.append(item);
    }

    function point(line, x) {
      const p = line.points[lowerBound(line.points,x)];
      return p && p[0] === x && p[1] !== null ? p : null;
    }
    function render() {
      width = canvas.clientWidth;
      if (!width) return;
      right = width - 16;
      const scale = devicePixelRatio || 1;
      canvas.width = Math.round(width * scale);
      canvas.height = Math.round(262 * scale);
      ctx.scale(scale,scale);
      reset.disabled = !zoom;
      readout.hidden = true;
      const actual = new Set();
      y0 = Infinity; y1 = -Infinity;
      for (const line of series) if (line.visible) {
        for (let i=0; i<line.points.length; i++) {
          const [x,y] = line.points[i];
          if (y === null || (zoom && (x < zoom[0] || x > zoom[1]))) continue;
          actual.add(x);
          y0 = Math.min(y0,y,line.trend[i][1]); y1 = Math.max(y1,y,line.trend[i][1]);
        }
      }
      steps = [...actual].sort((a,b)=>a-b);
      selection = null;
      index = -1;
      if (!steps.length) {
        ctx.fillStyle = '#53675f';
        ctx.fillText('没有可见实测点',left,110);
      }
      host.dispatchEvent(new Event('chartdraw',{bubbles:true}));
      if (!steps.length) return;
      const [x0,x1] = zoom || [steps[0],steps.at(-1)];
      X = x => x0 === x1 ? (left+right)/2 : left+(right-left)*((x-x0)/(x1-x0));
      invert = px => x0+(x1-x0)*Math.min(1,Math.max(0,(px-left)/(right-left)));
      Y = y => y0 === y1 ? (top+bottom)/2 : bottom-(bottom-top)*((y-y0)/(y1-y0));
      drawLines();
      paint();
    }
    function drawLines() {
      if (!steps.length) return;
      ctx.clearRect(0,0,width,262);
      ctx.font = '12px system-ui';
      ctx.fillStyle = '#52675e';
      ctx.textAlign = 'left'; ctx.fillText(metric,left,15,right-left);
      ctx.textAlign = 'center'; ctx.fillText(axis === 'epoch' ? 'Epoch' : axis === 'step' ? 'Step' : axis,(left+right)/2,257,right-left);
      ctx.strokeStyle = '#dce6df'; ctx.lineWidth = 1;
      const tick = x => String(Number(x.toPrecision(4)));
      for (let i=0;i<=4;i++) {
        const y = bottom-i*(bottom-top)/4;
        ctx.beginPath();ctx.moveTo(left,y);ctx.lineTo(right,y);ctx.stroke();
        ctx.textAlign = 'right';
        if (y0 !== y1 || i === 2)
          ctx.fillText(tick(y0+(y1-y0)*i/4),left-7,y+4,left-10);
      }
      const lo = invert(left), hi = invert(right);
      const interval = (hi-lo)/Math.max(1,Math.floor((right-left)/76));
      const unit = 10**Math.floor(Math.log10(interval));
      if (interval && unit) {
        const step = [1,2,2.5,5,10].find(f=>f*unit >= interval)*unit;
        const first = Math.ceil(lo/step);
        for (let i=0; i<width/40; i++) {
          const v = (first+i)*step;
          if (v > hi) break;
          ctx.textAlign = right-X(v)<25 ? 'right' : 'center';
          ctx.fillText(tick(v),X(v),bottom+17);
        }
      } else {
        ctx.textAlign = 'center';
        ctx.fillText(tick(steps[0]),X(steps[0]),bottom+17);
      }
      const active = highlighted?.visible ? highlighted : null;
      function stroke(line,points,alpha) {
        ctx.globalAlpha = active && line !== active ? alpha * .18 : alpha;
        ctx.strokeStyle = ctx.fillStyle = line.color;
        ctx.lineWidth = line === active && alpha === 1 ? 3 : 2;
        ctx.setLineDash(line.dash);
        let last = null, count = 0;
        ctx.beginPath();
        function finish() {
          if (count === 1) ctx.fillRect(X(last[0])-2,Y(last[1])-2,4,4);
          count = 0;
        }
        for (const p of points) {
          if (p[1] === null) {finish();continue;}
          const x = X(p[0]), y = Y(p[1]);
          if (x < left || x > right) continue;
          if (!count++) ctx.moveTo(x,y); else ctx.lineTo(x,y);
          if (steps.length < 70) ctx.fillRect(x-2,y-2,4,4);
          last = p;
        }
        finish();
        ctx.stroke(); ctx.setLineDash([]);
      }
      if (weight) for (const line of series) if (line.visible) stroke(line,line.points,.25);
      for (const line of series) if (line.visible && line !== active) stroke(line,line.trend,1);
      if (active) stroke(active,active.trend,1);
      ctx.globalAlpha = 1;
      // Reuse the full-resolution plot. Pointer movement only draws the cursor.
      base.width = canvas.width;
      base.height = canvas.height;
      base.getContext('2d').drawImage(canvas,0,0);
    }
    function paint() {
      if (!steps.length) return;
      ctx.clearRect(0,0,width,262);
      ctx.drawImage(base,0,0,width,262);
      if (selection) {
        ctx.fillStyle = '#10776122';
        ctx.fillRect(selection[0],top,selection[1]-selection[0],bottom-top);
      }
      if (index < 0) return;
      const x = steps[index];
      ctx.lineWidth = 1;ctx.strokeStyle = '#778d85';
      ctx.beginPath(); ctx.moveTo(X(x),top);ctx.lineTo(X(x),bottom);ctx.stroke();
      const cells = document.createDocumentFragment();
      const cell = (value,color) => {
        const el = document.createElement('span');
        el.textContent = value;
        if (color) el.style.color = color;
        cells.append(el);
      };
      cell(axis+' '+x);
      cell(weight ? '原始' : metric);
      if (weight) cell('平滑');
      let pointY = top;
      for (const line of series) if (line.visible) {
        const p = point(line,x);
        const trend = p && line.trend[lowerBound(line.points,x)][1];
        cell(line.name,line.color);
        cell(p ? p[1] : '—');
        if (weight) cell(p ? Number(trend.toPrecision(7)) : '—');
        if (p) {
          pointY = Y(p[1]);
          if (weight) {
            ctx.fillStyle = line.color;
            ctx.fillRect(X(x)-3,Y(trend)-3,6,6);
          }
          ctx.strokeStyle = line.color;
          ctx.globalAlpha = .28;
          ctx.beginPath();ctx.moveTo(left,Y(p[1]));ctx.lineTo(X(x),Y(p[1]));ctx.stroke();
          ctx.globalAlpha = 1;
          ctx.fillStyle = line.color;ctx.beginPath();ctx.arc(X(x),Y(p[1]),4,0,Math.PI*2);ctx.fill();
        }
      }
      readout.hidden = !!selection;
      if (selection) return;
      readout.replaceChildren(cells);
      readout.style.gridTemplateColumns = weight ? '1fr auto auto' : '1fr auto';
      const px = X(x), w = readout.offsetWidth, h = readout.offsetHeight;
      const leftEdge = px+w+16 <= width ? px+14 : px-w-14;
      readout.style.left = Math.max(0,Math.min(width-w,leftEdge))+'px';
      readout.style.top = Math.max(0,Math.min(262-h,pointY-h/2))+'px';
    }
    const localX = event => event.clientX - canvas.getBoundingClientRect().left;
    function hover(px) {
      if (!steps.length) return;
      const x = invert(px);
      let lo = 0, hi = steps.length-1;
      while (lo < hi) {
        const mid = (lo+hi) >>> 1;
        if (steps[mid] < x) lo = mid+1; else hi = mid;
      }
      index = lo && x-steps[lo-1] < steps[lo]-x ? lo-1 : lo;
      paint();
    }
    canvas.onpointerdown = e => {
      if (!steps.length) return;
      dragging = localX(e);
      canvas.setPointerCapture(e.pointerId);
      hover(dragging);
    };
    canvas.onpointermove = e => {
      if (dragging !== null) selection = [dragging,localX(e)];
      hover(localX(e));
    };
    function dismiss() {
      index = -1;
      readout.hidden = true;
      paint();
    }
    canvas.onpointerleave = e => {
      if (dragging === null && e.pointerType === 'mouse') dismiss();
    };
    canvas.onblur = dismiss;
    canvas.onpointercancel = () => {dragging = selection = null;dismiss();};
    canvas.onpointerup = e => {
      const start = dragging, end = localX(e);
      dragging = selection = null;
      if (start !== null && Math.abs(end-start)>8 && !document.body.classList.contains('asking')) {
        const range = [invert(start),invert(end)].sort((a,b)=>a-b);
        if (steps.some(x=>x>=range[0] && x<=range[1])) {zoom = range;render();return;}
      }
      hover(end);
    };
    canvas.onkeydown = e => {
      if (e.key === 'Escape') {dismiss();return;}
      if (e.key === 'Home') {reset.click();return;}
      if (!steps.length || !['ArrowLeft','ArrowRight'].includes(e.key)) return;
      e.preventDefault();
      index = Math.min(steps.length-1,Math.max(0,index+(e.key==='ArrowRight'?1:-1)));
      paint();
    };
    host.hits = e => {
      if (!steps.length) return [];
      if (e.detail) hover(localX(e));
      if (index < 0) return [];
      const rect = canvas.getBoundingClientRect();
      const hits = [];
      for (const line of series) if (line.visible) {
        const p = point(line,steps[index]);
        if (p && (!e.detail || Math.hypot(X(p[0])-localX(e),Y(p[1])-e.clientY+rect.top)<=12))
          hits.push({series:line.name,axis,metric,x:p[0],value:p[1]});
      }
      return hits;
    };
    host.locate = a => {
      const rect = canvas.getBoundingClientRect();
      if (!a.series) return host.getBoundingClientRect();
      if (!steps.length || !series.some(s=>s.visible && s.name===a.series) || !steps.includes(a.x)) return null;
      return {right:rect.left+X(a.x),top:rect.top+Y(a.value),height:0};
    };
    const observer = new ResizeObserver(()=>{if (!canvas.isConnected) observer.disconnect();else render();});
    host.disposeChart=()=>observer.disconnect();
    observer.observe(canvas);
    render();
  });
