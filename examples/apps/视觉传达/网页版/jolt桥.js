/* ============================================================
   Jolt 后端桥接层
   ------------------------------------------------------------
   原版界面照旧，只把它唯一的 api(path, body) 换掉：
   同一个调用，转成一次 Jolt 脚本执行。
   ============================================================ */
(function () {

  const SCRIPTS = {
    t2i: '接口/文生图.jol',
    upscale: '接口/放大.jol',
    vectorize: '接口/矢量.jol',
    retouch: '接口/修图.jol',
    textfix: '接口/文修图.jol',
    adobe: '接口/接管.jol',
    poster: '接口/海报.jol',
    illus: '接口/插画.jol'
  };

  async function run(script, args) {
    const r = await fetch('/api/run', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ script, args: (args || []).filter(a => a !== '' && a != null) })
    });
    return await r.json();
  }

  // 数据 URL 先落盘，拿到文件名
  async function saveData(dataUrl, hint) {
    const r = await fetch('/api/save', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ data: dataUrl, name: hint })
    });
    const d = await r.json();
    if (!d.ok) throw new Error(d.error || '上传失败');
    return d.path;
  }

  // 输入可能是「已有文件名」也可能是 dataURL
  async function srcPath(body, hint) {
    if (body.data) return await saveData(body.data, hint);
    if (body.file) return '成品/' + body.file;
    if (body.name) return '成品/' + body.name;
    throw new Error('请先选一张图片');
  }

  const first = d => (d.files || [])[0];

  // 把脚本输出的「键：值」行收成一个对象
  const BRIEF_MAP = {
    '创意主题': '创意主题', '主标题': '主标题', '副标题': '副标题',
    '主文案': '主文案', '辅助文案': '辅助文案', '配色方案': '配色方案',
    '字体建议': '字体建议', '版式建议': '版式建议', '图像提示词': '图像提示词'
  };
  function parseBrief(out) {
    const data = {};
    (out || '').split('\n').forEach(line => {
      const m = line.match(/^([^：:]{2,6})[：:]([\s\S]*)$/);
      if (!m) return;
      const k = BRIEF_MAP[m[1].trim()];
      if (k) data[k] = m[2].trim();
    });
    return data;
  }

  const errText = d => {
    const raw = (d.stderr || d.error || '执行失败').split('\n').filter(Boolean);
    return (raw[raw.length - 1] || '执行失败').slice(-260);
  };

  /* ---------- 风格模板：存到 数据/风格.json ---------- */
  async function readStyles() {
    const d = await fetch('/api/store?ns=风格').then(r => r.json()).catch(() => ({ items: [] }));
    return d.items || [];
  }
  async function writeStyles(items) {
    await fetch('/api/store', {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ns: '风格', items })
    });
    return items;
  }

  const MAP = {
    /* ---------- 配置：界面可能走 api() 也可能走 fetch ---------- */
    '/api/config': async () => ({ ok: true, config: CFG }),
    '/api/probe': async () => {
      const p = await fetch('/api/probe').then(r => r.json()).catch(() => ({}));
      return Object.assign({ ok: true }, p);
    },
    /* ---------- 文生图 ---------- */
    '/api/t2i': async b => {
      const d = await run(SCRIPTS.t2i, ['--提示', b.prompt || '', '--尺寸', String(b.size || 1024), '--风格', b.style || '', '--张数', String(b.count || 1)]);
      if (!d.ok) return { ok: true, items: [{ ok: false, error: errText(d) }], ref: null };
      const f = first(d);
      if (!f) return { ok: true, items: [{ ok: false, error: '没有产出图片' }], ref: null };
      return {
        ok: true, ref: null, ref_warn: '',
        items: [{ ok: true, file: f.name, ms: Math.round((d.seconds || 0) * 1000) }]
      };
    },

    /* ---------- 无损放大 ---------- */
    '/api/upscale': async b => {
      const src = await srcPath(b, '上传');
      const d = await run(SCRIPTS.upscale, ['--图片', src,
        '--倍数', String(b.scale || 2), '--dpi', String(b.dpi || 300)]);
      if (!d.ok) throw new Error(errText(d));
      const f = first(d);
      if (!f) throw new Error('没有产出文件');
      return {
        ok: true, file: f.name, dst: [f.w || 0, f.h || 0],
        ms: Math.round((d.seconds || 0) * 1000), ref: null, ref_warn: ''
      };
    },

    /* ---------- 图片转矢量 ---------- */
    '/api/vectorize': async b => {
      const src = await srcPath(b, '上传');
      const d = await run(SCRIPTS.vectorize, ['--图片', src,
        '--颜色数', String(b.colors || 8), '--细节', String(b.detail || 'medium')]);
      if (!d.ok) throw new Error(errText(d));
      const f = first(d);
      if (!f) throw new Error('没有产出 SVG');
      const txt = await fetch('/' + f.path).then(r => r.text()).catch(() => '');
      return {
        ok: true, file: f.name, svg: f.name,
        layers: (txt.match(/fill=/g) || []).length,
        subpaths: (txt.match(/<path/g) || []).length,
        size: f.size, ms: Math.round((d.seconds || 0) * 1000)
      };
    },

    /* ---------- 图片修图（本地） ---------- */
    '/api/retouch': async b => {
      const src = await srcPath(b, '上传');
      const adj = b.adjust || {};
      const args = ['--图片', src,
        '--亮度', String(adj.brightness || 1),
        '--对比', String(adj.contrast || 1),
        '--饱和', String(adj.saturation || 1),
        '--冷暖', String(adj.warmth || 0),
        '--滤镜', String(b.filter || adj.filter || ''),
        '--旋转', String(b.rotate || adj.rotate || 0)];
      const d = await run(SCRIPTS.retouch, args);
      if (!d.ok) throw new Error(errText(d));
      const f = first(d);
      if (!f) throw new Error('没有产出文件');
      return { ok: true, file: f.name, ms: Math.round((d.seconds || 0) * 1000) };
    },

    /* ---------- 文修图（多候选） ---------- */
    '/api/textfix': async b => {
      const src = await srcPath(b, '上传');
      const d = await run(SCRIPTS.textfix, ['--图片', src,
        '--要求', b.prompt || b.instr || '', '--候选', String(b.count || 1)]);
      if (!d.ok) return { ok: true, items: [{ ok: false, error: errText(d) }] };
      const items = (d.files || []).map(f => ({
        ok: true, file: f.name, ms: Math.round((d.seconds || 0) * 1000)
      }));
      return { ok: true, ref: null, items: items.length ? items : [{ ok: false, error: '没有产出' }] };
    },

    /* ---------- 导出 DPI ---------- */
    '/api/export/dpi': async b => {
      const src = await srcPath(b, '上传');
      const d = await run(SCRIPTS.upscale, ['--图片', src, '--倍数', '1', '--dpi', String(b.dpi || 300)]);
      if (!d.ok) throw new Error(errText(d));
      const f = first(d);
      return { ok: true, file: f ? f.name : '', ms: Math.round((d.seconds || 0) * 1000) };
    },

    /* ---------- 作品列表 ---------- */
    '/api/shutdown': async () => {
      await fetch('/api/shutdown', { method: 'POST', headers: {'Content-Type':'application/json'}, body: '{}' });
      document.body.innerHTML = '<div style="height:100vh;display:flex;align-items:center;justify-content:center;background:#07120E;color:#33DE9C;font-family:system-ui;font-size:18px">已退出，可以关闭窗口了</div>';
      setTimeout(() => window.close(), 900);
      return { ok: true };
    },

    '/api/outputs/list': async () => {
      const d = await fetch('/api/images').then(r => r.json());
      const items = (d.images || []).map(x => ({
        name: x.path.split('/').pop(),
        path: x.path,
        size: x.size,
        mtime: x.mtime,
        url: '/' + x.path
      }));
      return { ok: true, items };
    },

    /* ---------- 风格模板 ---------- */
    '/api/style/save': async b => {
      const s = (b && b.style) || {};
      const items = await readStyles();
      const item = Object.assign({ id: 's' + Date.now() }, s);
      const i = items.findIndex(x => x.name === item.name);
      if (i >= 0) items[i] = item; else items.unshift(item);
      await writeStyles(items);
      return { ok: true, styles: items };
    },
    '/api/style/delete': async b => {
      const items = (await readStyles()).filter(x => x.id !== b.id && x.name !== b.id);
      await writeStyles(items);
      return { ok: true, styles: items };
    },

    /* ---------- 设置 ---------- */
    '/api/config/save': async b => {
      const cfg = (b && b.config) || {};
      await fetch('/api/store', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ns: '设置', items: [cfg] })
      });
      return { ok: true, configured: !!cfg.api_key || cfg.provider === 'ollama' || true };
    },
    '/api/provider': async b => {
      const prov = b.provider || 'ollama';
      return {
        ok: true,
        config: {
          provider: prov,
          base_url: prov === 'ollama' ? 'http://127.0.0.1:11434/v1' : '',
          text_model: prov === 'ollama' ? 'qwen3:8b' : '',
          image_model: '本地 ComfyUI'
        }
      };
    },
    '/api/models': async () => {
      const d = await fetch('/api/models').then(r => r.json()).catch(() => ({}));
      return { ok: true, text: d.text || [], image: d.image || [] };
    },
    '/api/test': async () => {
      const p = await fetch('/api/probe').then(r => r.json()).catch(() => ({}));
      if (p.can_ai) return { ok: true, reply: '模型可用（' + (p.model || '本地') + '）' };
      throw new Error('模型未就绪，先运行 jolt setup 配置');
    },

    /* ---------- 海报方案 ---------- */
    '/api/plan': async b => {
      const d = await run('接口/策划.jol', [
        '--品牌', b.brand || '', '--场景', b.scene || '', '--风格', b.style || '',
        '--语气', b.tone || '', '--比例', b.ratio || '', '--简报', b.brief || '',
        '--补充', b.extra || ''
      ]);
      if (!d.ok) return { ok: true, plans: [{ ok: false, error: errText(d) }] };
      return {
        ok: true, elapsed_ms: Math.round((d.seconds || 0) * 1000),
        plans: [{ ok: true, variant: 'A', angle: b.brand || '', data: parseBrief(d.stdout) }]
      };
    },
    '/api/refine': async b => {
      const d = await run('接口/策划.jol', [
        '--品牌', b.brand || '', '--场景', b.scene || '', '--风格', b.style || '',
        '--语气', b.tone || '', '--比例', b.ratio || '', '--简报', b.brief || '',
        '--补充', b.extra || '', '--意见', (b.refine_notes || []).join('；')
      ]);
      if (!d.ok) return { ok: true, plans: [{ ok: false, error: errText(d) }] };
      return {
        ok: true, elapsed_ms: Math.round((d.seconds || 0) * 1000),
        plans: [{ ok: true, variant: 'A', angle: b.brand || '', data: parseBrief(d.stdout) }]
      };
    },

    /* ---------- 海报文案（brief） ---------- */
    '/api/brief/build': async b => {
      const d = await run(SCRIPTS.poster, ['--主题', b.theme || b.topic || '海报',
        '--用途', b.use || '', '--风格', b.style || '']);
      const out = {};
      (d.stdout || '').split('\n').forEach(line => {
        const m = line.match(/^([^：:]+)[：:](.*)$/);
        if (m) out[m[1].trim()] = m[2].trim();
      });
      return { ok: true, brief: out, raw: d.stdout || '', ref: null };
    }
  };

  // 替换唯一的后端入口。界面的脚本可能比本文件晚执行，所以轮询等待它出现。
  const patched = async function (path, body) {
    const fn = MAP[path];
    if (!fn) throw new Error('Jolt 版尚未接入：' + path);
    return await fn(body || {});
  };
  let tries = 0;
  function patchApi() {
    if (typeof api === 'function' && !api.__jolt) {
      patchApi.done = true;
      try { api = patched; window.api = patched; } catch (e) {}
    }
    if (!patchApi.done && tries++ < 400) setTimeout(patchApi, 25);
  }
  patchApi();

  /* ---------- 少数直接 fetch 的接口，就地应答 ---------- */
  const json = obj => new Response(JSON.stringify(obj), {
    status: 200, headers: { 'Content-Type': 'application/json; charset=utf-8' }
  });

  const CFG = {
    configured: true,
    provider: 'ollama', base_url: 'http://127.0.0.1:11434/v1',
    provider_name: 'Jolt 本地引擎',
    text_model: 'qwen3:8b',
    image_model: '本地 ComfyUI',
    image_size: '1024x1024',
    output_dir: 'outputs',
    version: '2.5',
    output_dist: '',
    providers: [
      { key: 'doubao', nm: '豆包 · 火山方舟', ds: '云端模型（需自行配置 Key）', tg: '云端' },
      { key: 'zhipu', nm: '智谱 GLM', ds: 'GLM-4.7-Flash 文本 + CogView-3-Flash 图像', tg: '免费' },
      { key: 'siliconflow', nm: '硅基流动', ds: '注册赠免费额度', tg: '免费额度' },
      { key: 'ollama', nm: '本地 Ollama', ds: '本机离线运行，无需联网与密钥', tg: '当前离线' }
    ],
    org: ['盐城幼儿师范高等专科学校', '盐城市品源广告传媒有限公司']
  };

  const rawFetch = window.fetch.bind(window);
  window.fetch = async function (url, opt) {
    const u = String(url).split('?')[0];
    if (u === '/api/config') return json({ ok: true, config: CFG });
    if (u === '/api/style/list') return json({ ok: true, items: await readStyles() });
    if (u === '/api/adobe/status') return json({ ok: true, photoshop: false, illustrator: false, installed: [] });
    if (u === '/api/adobe/design') {
      const d = await run(SCRIPTS.adobe, ['--主题', (opt && opt.body) ? '海报' : '海报']);
      return json({ ok: d.ok, file: '接管.jsx', raw: d.stdout || '' });
    }
    return rawFetch(url, opt);
  };

  // 告诉界面：后端是 Jolt
  window.__JOLT_BRIDGE__ = true;

  // 窗口心跳：窗口一关，服务自己退出
  function ping() {
    fetch('/api/ping', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' })
      .catch(() => {});
  }
  ping();
  setInterval(ping, 3000);
  window.addEventListener('beforeunload', () => {
    try { navigator.sendBeacon('/api/ping', '{}'); } catch (e) {}
  });

  console.log('Jolt 桥接层已就位');
})();
