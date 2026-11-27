async function 刷新报告() {
  const rows = await 租约台.getJSON('/api/互证');
  const tb = document.getElementById('报告表');
  tb.innerHTML = '';
  for (const r of rows) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.报告号) + '</td>' +
      '<td>' + 租约台.安全文本(租约台.格式化时刻(r.时刻)) + '</td>' +
      '<td>' + 租约台.安全文本(r.结论) + '</td>' +
      '<td>' + (r.是否对齐 ? '对齐' : '有差异') + '</td>' +
      '<td>' + 租约台.安全文本(r.差异摘要) + '</td>';
    tb.appendChild(tr);
  }
}

async function 刷新留痕() {
  const rows = await 租约台.getJSON('/api/留痕');
  const tb = document.getElementById('留痕表');
  tb.innerHTML = '';
  for (const r of rows.slice(0, 30)) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(租约台.格式化时刻(r.时刻)) + '</td>' +
      '<td>' + 租约台.安全文本(r.操作) + '</td>' +
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 租约台.安全文本(r.详情) + '</td>';
    tb.appendChild(tr);
  }
}

document.getElementById('跑互证').onclick = async () => {
  const rep = await 租约台.postJSON('/api/互证/跑', {});
  document.getElementById('互证详情').textContent = JSON.stringify(rep, null, 2);

  const 影 = document.getElementById('影子表');
  影.innerHTML = '';
  for (const r of rep.换键影子明细 || []) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.编号) + '</td>' +
      '<td>' + 租约台.安全文本(租约台.格式化时刻(r.时刻)) + '</td>' +
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 租约台.安全文本(r.原分片键) + '</td>' +
      '<td>' + 租约台.安全文本(r.新分片键) + '</td>' +
      '<td>' + 租约台.安全文本(r.来源) + '</td>' +
      '<td>' + 租约台.安全文本(r.结果) + '</td>';
    影.appendChild(tr);
  }
  document.getElementById('影子说明').textContent =
    '换键影子 ' + (rep.换键影子数 || 0) + ' 行；非法换键租约：' +
    ((rep.非法换键租约 || []).join('、') || '无') +
    '。影子轨只读，不回刷主表，与原键轨读集合分叉。';

  const 绑 = document.getElementById('绑定表');
  绑.innerHTML = '';
  for (const r of rep.合法绑定租约 || []) {
    const tr = document.createElement('tr');
    tr.innerHTML =
      '<td>' + 租约台.安全文本(r.租约号) + '</td>' +
      '<td>' + 租约台.安全文本(r.池键) + '</td>' +
      '<td>' + 租约台.安全文本(r.分片键 || '—') + '</td>';
    绑.appendChild(tr);
  }

  await 刷新报告();
  await 刷新留痕();
};

刷新报告();
刷新留痕();