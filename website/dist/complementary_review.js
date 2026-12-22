/* About-page review of discrepancies that still need adjudication. */
(function(root, factory) {
  'use strict';
  const api = factory();
  if (typeof module === 'object' && module.exports) module.exports = api;
  if (root) root.MetaComplementaryReview = api;
})(typeof window === 'undefined' ? null : window, function() {
  'use strict';
  const pageSize = 10;
  const definitions = [
    {key:'paper_conflicts', title:'Inconsistencies within papers', first:'source_a', second:'source_b', labels:['First passage','Second passage']},
    {key:'model_disagreements', title:'Human adjudication', first:'gpt', second:'opus', labels:['ChatGPT (provisional)','Claude']}
  ];
  function escape(value) {
    return String(value).replace(/[&<>"']/g, char => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[char]));
  }
  const number = value => value.toLocaleString('en-US');
  const doiOf = value => String(value || '').trim().replace(/^(?:doi:\s*|https?:\/\/(?:dx\.)?doi\.org\/)/i,'');
  function orderedRows(payload, definition) {
    const rows = payload?.[definition.key];
    if (payload?.schema_version !== 1 || !Array.isArray(rows)) throw Error('Could not read the saved review.');
    const fields = ['group','field','recommendation'];
    const model = definition.key === 'model_disagreements';
    for (const row of rows) {
      const validPaper = /^\d+$/.test(row?.pmid) || (model && !row?.pmid && /^10\.\d+\/\S+/.test(doiOf(row?.doi)));
      if (!validPaper || fields.some(key => typeof row[key] !== 'string' || !row[key].trim()))
        throw Error('Incomplete saved review finding.');
      for (const key of [definition.first,definition.second]) {
        if (model && row[key] === null) continue;
        if (typeof row[key] !== 'string' || (!model && !row[key].trim())) throw Error('Missing review passage.');
      }
    }
    return [...rows].sort((a,b) => a.group.localeCompare(b.group) || Number(a.pmid)-Number(b.pmid)
      || (!a.pmid && doiOf(a.doi).localeCompare(doiOf(b.doi))) || a.field.localeCompare(b.field));
  }
  function matchingRows(rows, group, query) {
    const term = doiOf(query).replace(/^pmid\s*:?\s*/i,'').toLowerCase();
    if (!group && !term) return rows;
    return rows.filter(row => (!group || group === row.group) && (!term || String(row.pmid || '').includes(term)
      || String(row.doi || '').toLowerCase().includes(term) || row.field.toLowerCase().includes(term)
      || String(row.id || '').toLowerCase().includes(term)));
  }
  function pageOf(rows, group, query, requested) {
    const matches = matchingRows(rows,group,query);
    const pages = Math.ceil(matches.length/pageSize);
    const page = Math.max(0,Math.min(Number.isInteger(requested) ? requested : 0,pages-1));
    return {rows:matches.slice(page*pageSize,(page+1)*pageSize), total:matches.length, pages, page};
  }
  function publicationLinks(row) {
    const pmid = escape(row.pmid || ''), doi = doiOf(row.doi);
    const links = [];
    if (pmid) links.push(`<a href="https://pubmed.ncbi.nlm.nih.gov/${pmid}/" target="_blank" rel="noopener noreferrer">${pmid}</a>`);
    if (doi) {
      const path = doi.split('/').map(encodeURIComponent).join('/');
      links.push(`<a href="https://doi.org/${escape(path)}" title="${escape(doi)}" target="_blank" rel="noopener noreferrer">${pmid ? 'DOI' : escape(doi)}</a>`);
    }
    return links.join('<br>');
  }
  function tableHTML(rows, definition, astra) {
    let previousGroup;
    const groups = [];
    const model = definition.key === 'model_disagreements';
    for (const row of rows) {
      if (row.group !== previousGroup) {
        groups.push({group:row.group, body:[]});
        previousGroup = row.group;
      }
      const selected=row.main_text_side;
      const values = [row.field,row[definition.first],row[definition.second],selected?(row.main_text_value||'Use the main-text result.'):row.recommendation];
      const cells = values.map((value,i) => {
        let text = value?.trim() ? escape(value) : '<em>Not recorded</em>';
        if (i === 0 && model && row.id) text += '<br><small class="review-count">'+escape(row.id)+'</small>';
        if (!row.main_text_value && ((i===1 && selected===definition.first) || (i===2 && selected===definition.second))) text = '<strong>'+text+'</strong>';
        return '<td>'+text+'</td>';
      });
      groups[groups.length-1].body.push(`<tr><td>${publicationLinks(row)}</td>${cells.join('')}</tr>`);
    }
    const bodies = groups.map(({group,body}) => `<tbody><tr><th scope="rowgroup" colspan="5">${escape(group)}</th></tr>${body.join('')}</tbody>`).join('');
    const labels = [model ? 'PMID / DOI' : 'PMID','Field',...definition.labels,model && astra ? 'Astra review' : 'Decision or review note'];
    return `<table class="review-evidence-table" aria-label="${definition.title}"><thead><tr>${labels.map(label => '<th scope="col">'+label+'</th>').join('')}</tr></thead>${bodies}</table>`;
  }
  function queueHTML(astra) {
    const rule = 'Pending human review, the site uses ChatGPT’s result provisionally. If ChatGPT supplied no value, the field stays empty.';
    if (!astra) return '<p>'+rule+'</p>';
    const {csv,reports,rows,as_of,screening,extraction} = astra;
    const download = /^metaMelanomaTrials_human_adjudication_[\w.-]+\.csv$/.test(csv)
      ? `<a class="secondary-button" href="./data/${escape(csv)}" download>Download full CSV</a>` : '';
    return `<div class="review-controls">${download}<span class="review-count">As of ${escape(as_of)}</span></div>
      <p><strong>${number(rows)} ${rows === 1 ? 'discrepancy' : 'discrepancies'}</strong> in ${number(reports)} ${reports === 1 ? 'report' : 'reports'} · ${number(screening)} screening · ${number(extraction)} extraction</p>
      <p>The site applies Astra’s resolved decisions. Only unresolved R2 and R3 discrepancies appear here. ${rule}</p>`;
  }
  function drawSection(section, definition, rows, previous, astra) {
    const groups = [...new Set(rows.map(row => row.group))];
    section.className = 'panel evidence-review-section';
    const titleId = 'review-'+definition.key;
    section.setAttribute('aria-labelledby',titleId);
    section.innerHTML = `<h2 id="${titleId}">${definition.title}</h2>`;
    const model = definition.key === 'model_disagreements';
    if (model) section.insertAdjacentHTML('beforeend',queueHTML(astra));
    if (!rows.length) {
      section.insertAdjacentHTML('beforeend','<p role="status">No findings awaiting review.</p>');
      return;
    }
    section.insertAdjacentHTML('beforeend',`<div class="review-controls"><label>Group <select><option value="">All groups</option>${groups.map(group => '<option>'+escape(group)+'</option>').join('')}</select></label>
      <label>${model ? 'PMID, DOI, field or ID' : 'PMID or field'} <input type="search" autocomplete="off" placeholder="Search"></label></div>
      <div class="review-controls"><p class="review-count" role="status"></p>
      <div class="review-pagination"><button class="secondary-button" type="button" data-move="-1">Previous</button>
      <label>Page <input type="number" min="1" step="1" inputmode="numeric" style="width:5rem"> <span></span></label>
      <button class="secondary-button" type="button" data-move="1">Next</button></div></div>
      <div class="published-review-scroll" role="region" aria-label="${definition.title} table" tabindex="0"></div>`);
    const group = section.querySelector('select'), search = section.querySelector('input[type="search"]');
    const count = section.querySelector('[role="status"]'), table = section.querySelector('[role="region"]');
    const navigation = section.querySelector('.review-pagination');
    const buttons = [...navigation.querySelectorAll('button')];
    const jump = navigation.querySelector('input'), lastPage = navigation.querySelector('span');
    let page = previous?.page || 0;
    if (previous) {
      group.value = groups.includes(previous.group) ? previous.group : '';
      search.value = previous.query;
    }
    // Keep the filtered set across page changes. Only ten rows enter the DOM.
    let matches = matchingRows(rows,group.value,search.value);
    function render(requested) {
      const view = pageOf(matches,'','',requested);
      page = view.page;
      const n = view.total.toLocaleString('en-US');
      const range = view.pages > 1 ? ' · '+(page*pageSize+1).toLocaleString('en-US')+'–'+(page*pageSize+view.rows.length).toLocaleString('en-US')+' shown' : '';
      count.textContent = view.total ? n+' '+(view.total===1?'finding':'findings')+range : 'No findings match this selection.';
      table.innerHTML = view.total ? tableHTML(view.rows,definition,astra) : '';
      table.hidden = !view.total;
      navigation.hidden = view.pages <= 1;
      jump.max = Math.max(1,view.pages);
      jump.value = page+1;
      lastPage.textContent = 'of '+number(view.pages);
      buttons[0].disabled = page === 0;
      buttons[1].disabled = page+1 >= view.pages;
    }
    function filter() {
      matches = matchingRows(rows,group.value,search.value);
      render(0);
    }
    group.addEventListener('change',filter);
    search.addEventListener('input',filter);
    jump.addEventListener('change',()=>render(Number(jump.value)-1));
    jump.addEventListener('keydown',event=>{if (event.key==='Enter') {event.preventDefault(); render(Number(jump.value)-1);}});
    for (const button of buttons) button.addEventListener('click',()=>render(page+Number(button.dataset.move)));
    render(page);
    return () => ({group:group.value, query:search.value, page});
  }
  function create(host) {
    let loaded = false, pending, previous = [];
    async function load(force=false) {
      if (pending || (loaded && !force)) return pending;
      pending = (async () => {
        try {
          const response = await fetch('./data/complementary_review.json',{cache:'no-cache'});
          if (!response.ok) throw Error('Saved review unavailable.');
          const payload = await response.json();
          const tables = definitions.map(def => orderedRows(payload,def));
          const sections = definitions.map(() => host.ownerDocument.createElement('section'));
          const saved=globalThis.SharedView?.read('about');
          previous = definitions.map((def,i) => {
            const view=saved?.[def.key];
            const initial=typeof view?.query==='string' && Number.isSafeInteger(view.page) ? view : undefined;
            return drawSection(sections[i],def,tables[i],previous[i]?.() || initial,payload.astra);
          });
          globalThis.SharedView?.register('about',()=>Object.fromEntries(definitions.map((def,i)=>[def.key,previous[i]?.()])));
          if (payload.astra) sections.reverse();
          host.replaceChildren(...sections);
          loaded = true;
        } catch {
          // The article screening counts and contact remain usable independently.
          let message = host.querySelector('.review-load-error');
          if (!message) {
            message = host.ownerDocument.createElement('p');
            message.className = 'review-load-error';
            message.setAttribute('role','status');
            if (loaded) host.prepend(message); else host.replaceChildren(message);
          }
          message.innerHTML = 'The saved review tables could not be loaded. <button class="secondary-button" type="button">Try again</button>';
          message.querySelector('button').addEventListener('click',()=>load(true));
        } finally {
          pending = null;
        }
      })();
      return pending;
    }
    return {load};
  }
  return {create,orderedRows,pageOf,tableHTML,queueHTML,definitions};
});
