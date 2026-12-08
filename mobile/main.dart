// 医药向量 RAG 问答系统 · 方案 B —— Flutter 移动端最小壳（参考实现）
//
// 只依赖 http 包：flutter pub add http
// 只调用三个接口：GET /health、GET /demo/cases、POST /ask
// 与网页端共用同一个服务实例，答案 / 证据 / 分段耗时完全一致。
//
// 用 --dart-define=MEDQA_BASE_URL=https://... 配置同一验收服务。

import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;

const String baseUrl = String.fromEnvironment('MEDQA_BASE_URL');
const _timeout = Duration(seconds: 60);

void main() => runApp(const MedQaApp());

class MedQaApp extends StatelessWidget {
  const MedQaApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '医药问答 · 方案 B',
      theme: ThemeData(
        colorScheme: ColorScheme.fromSeed(seedColor: const Color(0xFF0F6E56)),
        useMaterial3: true,
      ),
      home: const HomePage(),
    );
  }
}

class HomePage extends StatefulWidget {
  const HomePage({super.key});
  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final TextEditingController _q = TextEditingController();
  final String _sessionId = 'flutter-${DateTime.now().millisecondsSinceEpoch}';

  String _health = '连接中…';
  List<String> _cases = [];
  Map<String, dynamic>? _result;
  bool _loading = false;

  @override
  void initState() {
    super.initState();
    _boot();
  }

  Future<void> _boot() async {
    try {
      final uri = Uri.tryParse(baseUrl);
      if (uri == null || !uri.hasAuthority || !{'http', 'https'}.contains(uri.scheme)) {
        throw const FormatException('构建时请设置 MEDQA_BASE_URL');
      }
      final h = await http.get(_endpoint('/health')).timeout(_timeout);
      if (h.statusCode != 200) throw FormatException('健康接口 HTTP ${h.statusCode}');
      final hd = jsonDecode(utf8.decode(h.bodyBytes)) as Map<String, dynamic>;
      final c = await http.get(_endpoint('/demo/cases')).timeout(_timeout);
      if (c.statusCode != 200) throw FormatException('演示接口 HTTP ${c.statusCode}');
      final cd = jsonDecode(utf8.decode(c.bodyBytes)) as List<dynamic>;
      final vector = hd['vector'] as Map<String, dynamic>? ?? {};
      final embed = hd['embedding'] as Map<String, dynamic>? ?? {};
      final llm = hd['llm_api'] as Map<String, dynamic>? ?? {};
      if (!mounted) return;
      setState(() {
        _health = '向量库 ${vector['backend'] ?? '-'} / ${vector['count'] ?? 0} 条'
            ' · 嵌入 ${embed['backend'] ?? '-'}'
            ' · 生成 ${llm['backend'] ?? '-'}';
        _cases = cd.map((e) => e.toString()).toList();
      });
    } catch (e) {
      if (mounted) setState(() => _health = '服务未就绪：$e');
    }
  }

  Future<void> _ask(String question) async {
    if (question.trim().isEmpty || _loading) return;
    setState(() => _loading = true);
    try {
      final resp = await http.post(
        _endpoint('/ask'),
        headers: {'Content-Type': 'application/json'},
        body: jsonEncode({'question': question, 'session_id': _sessionId}),
      ).timeout(_timeout);
      if (resp.statusCode != 200) throw FormatException('问答接口 HTTP ${resp.statusCode}');
      if (!mounted) return;
      setState(() => _result =
          jsonDecode(utf8.decode(resp.bodyBytes)) as Map<String, dynamic>);
    } catch (e) {
      if (mounted) setState(() => _result = {'status': 'api_error', 'answer': '请求失败：$e'});
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  Uri _endpoint(String path) => Uri.parse(baseUrl).resolve(path);

  @override
  void dispose() {
    _q.dispose();
    super.dispose();
  }

  Color _statusColor(String s) {
    switch (s) {
      case 'ok':
        return const Color(0xFF0F6E56);
      case 'safety':
      case 'api_error':
        return const Color(0xFFB42318);
      case 'empty':
        return const Color(0xFF9A6700);
      case 'clarify':
        return const Color(0xFF5B6572);
      default:
        return Colors.grey;
    }
  }

  @override
  Widget build(BuildContext context) {
    final r = _result;
    final ev = (r?['evidence'] as List<dynamic>?) ?? [];
    final t = (r?['timings'] as Map<String, dynamic>?) ?? {};
    return Scaffold(
      appBar: AppBar(
        title: const Text('医药问答 · 方案 B'),
        backgroundColor: const Color(0xFF0F6E56),
        foregroundColor: Colors.white,
      ),
      body: ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Text(_health, style: const TextStyle(fontSize: 12, color: Colors.black54)),
          const SizedBox(height: 12),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: _cases
                .map((c) => ActionChip(
                      label: Text(c, style: const TextStyle(fontSize: 12)),
                      onPressed: () {
                        _q.text = c;
                        _ask(c);
                      },
                    ))
                .toList(),
          ),
          const SizedBox(height: 16),
          if (_loading) const LinearProgressIndicator(),
          if (r != null) ...[
            Wrap(spacing: 8, runSpacing: 8, children: [
              Chip(
                label: Text('status=${r['status']}',
                    style: const TextStyle(color: Colors.white)),
                backgroundColor: _statusColor(r['status'] ?? ''),
              ),
              Chip(label: Text('检索 ${r['retrieval_mode'] ?? '—'}')),
              Chip(label: Text('${t['total'] ?? 0} ms')),
            ]),
            const SizedBox(height: 10),
            Text(r['answer'] ?? '', style: const TextStyle(fontSize: 15, height: 1.7)),
            const Divider(height: 24),
            Text('证据（${ev.length} 条）',
                style: const TextStyle(fontSize: 12, color: Colors.black54)),
            ...ev.take(4).toList().asMap().entries.map((it) {
              final e = it.value as Map<String, dynamic>;
              return Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '[${it.key + 1}] ${e['source'] ?? e['doc_id'] ?? '-'}'
                      ' · ${e['section'] ?? '正文'}'
                      ' · ${e['score'] ?? 0}',
                      style: const TextStyle(
                          fontSize: 12,
                          color: Color(0xFF0F6E56),
                          fontWeight: FontWeight.w600),
                    ),
                    Text(
                      (e['text'] ?? '').toString().replaceAll('\n', ' '),
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 12, color: Colors.black54, height: 1.6),
                    ),
                  ],
                ),
              );
            }),
            const Divider(height: 24),
            Text(
              '耗时：向量化 ${t['embed'] ?? 0} ms · 检索 ${t['search'] ?? 0} ms'
              ' · 生成 ${t['llm'] ?? 0} ms · 校验 ${t['verify'] ?? 0} ms',
              style: const TextStyle(fontSize: 12, color: Colors.black54),
            ),
          ],
        ],
      ),
      bottomNavigationBar: Padding(
        padding: EdgeInsets.only(
            left: 12, right: 12, bottom: MediaQuery.of(context).viewInsets.bottom + 12),
        child: Row(children: [
          Expanded(
              child: TextField(
                  controller: _q,
                  decoration: const InputDecoration(
                      hintText: '例如：风热感冒吃什么药',
                      border: OutlineInputBorder()))),
          const SizedBox(width: 8),
          FilledButton(onPressed: () => _ask(_q.text), child: const Text('发送')),
        ]),
      ),
    );
  }
}
