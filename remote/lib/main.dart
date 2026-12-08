import 'dart:async';
import 'dart:convert';
import 'package:flutter/material.dart';
import 'package:http/http.dart' as http;
import 'package:receive_sharing_intent/receive_sharing_intent.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:speech_to_text/speech_to_text.dart' as stt;

void main() => runApp(const NostromoRemoteApp());

class NostromoRemoteApp extends StatelessWidget {
  const NostromoRemoteApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: 'Nostromo Remote',
      theme: ThemeData.dark().copyWith(
        colorScheme: ColorScheme.dark(
          primary: const Color(0xFF33FF00),
          secondary: const Color(0xFF33FF00),
          surface: const Color(0xFF0A0A0A),
        ),
        scaffoldBackgroundColor: const Color(0xFF0A0A0A),
      ),
      home: const HomePage(),
      debugShowCheckedModeBanner: false,
    );
  }
}

class HomePage extends StatefulWidget {
  const HomePage({super.key});

  @override
  State<HomePage> createState() => _HomePageState();
}

class _HomePageState extends State<HomePage> {
  final _hostController = TextEditingController();
  String _status = 'STANDBY';
  String _lastSent = '';
  bool _connected = false;
  StreamSubscription? _shareSub;
  Timer? _pollTimer;
  List<String> _mirror = [];      // text of the active text screen
  String _mirrorKey = '';
  static const _mirrorScreens = {'1', '2', '3', '4'};
  static const _port = 8080;
  static const _prefKey = 'nostromo_host';
  static const _green = Color(0xFF33FF00);
  static const _dim = Color(0xFF146400);

  // Player state
  bool _playing = false;
  bool _paused = false;
  double _position = 0;
  double _duration = 0;
  int _volume = 100;
  bool _muted = false;

  // Screens and CARTOONS playlist
  List<Map<String, String>> _screens = [];
  String _activeScreen = '';
  List<String> _loopFiles = [];
  int _loopIndex = -1;
  String _loopName = '';
  static const _loopKey = '5';
  static const _mediaKey = '3';

  /// Transport buttons: CARTOONS always, MEDIA only while a video plays.
  bool get _showTransport =>
      _activeScreen == _loopKey || (_activeScreen == _mediaKey && _playing);

  /// Terminal mirror: text screens; MEDIA only between videos.
  bool get _showMirror =>
      _mirrorScreens.contains(_activeScreen) &&
      !(_activeScreen == _mediaKey && _playing);

  // Voice / text input
  final _stt = stt.SpeechToText();
  final _sayController = TextEditingController();
  bool _sttReady = false;
  bool _listening = false;
  bool _utteranceTaken = false;   // one final result per listen session
  String _lastVoiceText = '';
  DateTime _lastVoiceAt = DateTime.fromMillisecondsSinceEpoch(0);
  static const _appVersion = 'v1.2.0';
  bool? _speechOn;            // null = device has no voice output
  bool _speaking = false;
  String _voiceNote = '';

  @override
  void initState() {
    super.initState();
    _loadHost();
    _listenShare();
    _initSpeech();
  }

  @override
  void dispose() {
    _pollTimer?.cancel();
    _shareSub?.cancel();
    _hostController.dispose();
    _sayController.dispose();
    super.dispose();
  }

  // ─── Settings ──────────────────────────────────────────────

  Future<void> _loadHost() async {
    final prefs = await SharedPreferences.getInstance();
    final host = prefs.getString(_prefKey) ?? '';
    _hostController.text = host;
    if (host.isNotEmpty) _ping();
  }

  Future<void> _saveHost() async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefKey, _hostController.text.trim());
    _ping();
  }

  // ─── Network ───────────────────────────────────────────────

  String get _baseUrl => 'http://${_hostController.text.trim()}:$_port';

  Future<void> _ping() async {
    final host = _hostController.text.trim();
    if (host.isEmpty) return;

    setState(() => _status = 'CONNECTING...');
    try {
      final resp = await http
          .get(Uri.parse('$_baseUrl/ping'))
          .timeout(const Duration(seconds: 3));
      if (resp.statusCode == 200) {
        final data = jsonDecode(resp.body);
        setState(() {
          _connected = true;
          _status = 'LINK TO ${data['name'] ?? 'NOSTROMO'} ESTABLISHED';
        });
        _startPolling();
        _fetchScreens();
        _fetchLoop();
      } else {
        setState(() {
          _connected = false;
          _status = 'ERROR: ${resp.statusCode}';
        });
      }
    } catch (e) {
      setState(() {
        _connected = false;
        _status = 'NO SIGNAL';
      });
    }
  }

  Future<void> _sendUrl(String url) async {
    final host = _hostController.text.trim();
    if (host.isEmpty) {
      _showSnack('SET NOSTROMO ADDRESS FIRST');
      return;
    }

    setState(() => _status = 'TRANSMITTING...');
    try {
      final resp = await http
          .post(
            Uri.parse('$_baseUrl/play'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode({'url': url}),
          )
          .timeout(const Duration(seconds: 5));

      if (resp.statusCode == 200) {
        final data = jsonDecode(resp.body);
        setState(() {
          _status = 'TRANSMITTED: ${data['video_id'] ?? 'OK'}';
          _lastSent = url;
        });
        _showSnack('SENT TO NOSTROMO');
      } else {
        final data = jsonDecode(resp.body);
        setState(() => _status = 'ERROR: ${data['error'] ?? resp.statusCode}');
        _showSnack('SEND FAILED');
      }
    } catch (e) {
      setState(() => _status = 'TRANSMISSION FAILED');
      _showSnack('NO CONNECTION TO NOSTROMO');
    }
  }

  // ─── Player remote control ─────────────────────────────────

  void _startPolling() {
    _pollTimer?.cancel();
    _pollTimer = Timer.periodic(const Duration(seconds: 1), (_) {
      _fetchStatus();
      _fetchMirror();
    });
  }

  Future<void> _fetchStatus() async {
    final host = _hostController.text.trim();
    if (host.isEmpty) return;
    try {
      final resp = await http
          .get(Uri.parse('$_baseUrl/status'))
          .timeout(const Duration(seconds: 2));
      if (resp.statusCode == 200) {
        final data = jsonDecode(resp.body);
        setState(() {
          _playing = data['playing'] ?? false;
          _paused = data['paused'] ?? false;
          _position = (data['position'] ?? 0).toDouble();
          _duration = (data['duration'] ?? 0).toDouble();
          _volume = data['volume'] ?? 100;
          _muted = data['muted'] ?? false;
          _activeScreen = (data['screen'] ?? '').toString();
          final voice = data['voice'];
          if (voice is Map && voice['available'] == true) {
            _speechOn = voice['enabled'] == true;
            _speaking = voice['speaking'] == true;
          } else {
            _speechOn = null;
            _speaking = false;
          }
          final loop = data['loop'];
          if (loop is Map) {
            _loopIndex = (loop['index'] ?? -1) as int;
            _loopName = (loop['name'] ?? '').toString();
            if ((loop['count'] ?? 0) != _loopFiles.length) _fetchLoop();
          }
        });
      }
    } catch (_) {}
  }

  Future<void> _fetchMirror() async {
    if (!_mirrorScreens.contains(_activeScreen)) {
      if (_mirror.isNotEmpty) setState(() => _mirror = []);
      return;
    }
    final key = _activeScreen;
    try {
      final resp = await http
          .get(Uri.parse('$_baseUrl/text?key=$key&tail=150'))
          .timeout(const Duration(seconds: 2));
      if (resp.statusCode == 200 && mounted) {
        final data = jsonDecode(resp.body);
        final lines = (data['lines'] as List? ?? const []).cast<String>();
        setState(() {
          _mirror = lines;
          _mirrorKey = key;
        });
      }
    } catch (_) {}
  }

  Widget _mirrorView() {
    // Newest line at the bottom; reverse list keeps it in view while the
    // device prints, and still lets the user scroll back up.
    return Container(
      decoration: BoxDecoration(border: Border.all(color: _dim)),
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 6),
      child: ListView.builder(
        reverse: true,
        itemCount: _mirror.length,
        itemBuilder: (context, i) {
          final line = _mirror[_mirror.length - 1 - i];
          return Text(
            line.isEmpty ? ' ' : line,
            style: const TextStyle(
                color: _green, fontFamily: 'monospace', fontSize: 11, height: 1.25),
          );
        },
      ),
    );
  }

  Future<void> _fetchScreens() async {
    try {
      final resp = await http
          .get(Uri.parse('$_baseUrl/screens'))
          .timeout(const Duration(seconds: 3));
      if (resp.statusCode != 200) return;
      final data = jsonDecode(resp.body);
      final list = (data['screens'] as List? ?? [])
          .map((s) => {
                'key': s['key'].toString(),
                'name': s['name'].toString(),
              })
          .toList();
      setState(() {
        _screens = list;
        _activeScreen = (data['active'] ?? '').toString();
      });
    } catch (_) {}
  }

  Future<void> _fetchLoop() async {
    try {
      final resp = await http
          .get(Uri.parse('$_baseUrl/loop'))
          .timeout(const Duration(seconds: 3));
      if (resp.statusCode != 200) return;
      final data = jsonDecode(resp.body);
      setState(() {
        _loopFiles = List<String>.from(data['files'] ?? []);
        _loopIndex = (data['index'] ?? -1) as int;
        _loopName = (data['name'] ?? '').toString();
      });
    } catch (_) {}
  }

  Future<void> _postCommand(String endpoint, Map<String, dynamic> body) async {
    final host = _hostController.text.trim();
    if (host.isEmpty) return;
    try {
      await http
          .post(
            Uri.parse('$_baseUrl$endpoint'),
            headers: {'Content-Type': 'application/json'},
            body: jsonEncode(body),
          )
          .timeout(const Duration(seconds: 3));
      _fetchStatus();
    } catch (_) {}
  }

  void _seek(double seconds) => _postCommand('/seek', {'seconds': seconds});
  void _volumeChange(double delta) => _postCommand('/volume', {'delta': delta});
  void _togglePause() => _postCommand('/pause', {});
  void _stop() => _postCommand('/stop', {});
  void _switchScreen(String key) => _postCommand('/screen', {'key': key});

  void _toggleSpeech() {
    final on = !(_speechOn ?? false);
    setState(() => _speechOn = on);
    _postCommand('/voice', {'enabled': on});
  }

  void _hush() => _postCommand('/voice', {'stop': true});
  void _loopPlay(int index) => _postCommand('/loop/play', {'index': index});
  void _loopStep(int step) =>
      _postCommand(step > 0 ? '/loop/next' : '/loop/prev', {});

  String _fmtTime(double seconds) {
    final m = seconds ~/ 60;
    final s = (seconds % 60).toInt();
    return '$m:${s.toString().padLeft(2, '0')}';
  }

  // ─── Voice control ─────────────────────────────────────────

  Future<void> _initSpeech() async {
    try {
      final ok = await _stt.initialize(
        onStatus: (s) {
          if (!mounted) return;
          setState(() => _listening = s == 'listening');
        },
        onError: (e) {
          if (!mounted) return;
          setState(() {
            _listening = false;
            _voiceNote = 'VOICE: ${e.errorMsg}';
          });
        },
      );
      if (mounted) setState(() => _sttReady = ok);
    } catch (_) {
      if (mounted) setState(() => _sttReady = false);
    }
  }

  Future<void> _toggleListen() async {
    if (!_sttReady) {
      _showSnack('SPEECH RECOGNITION UNAVAILABLE');
      return;
    }
    if (_listening) {
      await _stt.stop();
      return;
    }
    setState(() {
      _voiceNote = '';
      _sayController.text = '';
    });
    _utteranceTaken = false;
    await _stt.listen(
      listenOptions: stt.SpeechListenOptions(
        localeId: 'ru_RU',
        listenFor: const Duration(seconds: 15),
        pauseFor: const Duration(seconds: 3),
        partialResults: true,
        cancelOnError: true,
      ),
      onResult: (r) {
        if (!mounted) return;
        setState(() => _sayController.text = r.recognizedWords);
        // Android delivers the final result twice (on pause and again on
        // stop); act on the first one only and end the session ourselves.
        final words = r.recognizedWords.trim();
        if (!r.finalResult || words.isEmpty) return;
        final now = DateTime.now();
        final repeat = words == _lastVoiceText &&
            now.difference(_lastVoiceAt) < const Duration(seconds: 20);
        if (_utteranceTaken || repeat) return;
        _utteranceTaken = true;
        _lastVoiceText = words;
        _lastVoiceAt = now;
        _stt.stop();
        _handleUtterance(words, 'voice');
      },
    );
  }

  void _sendTyped() {
    final text = _sayController.text.trim();
    if (text.isEmpty) return;
    _handleUtterance(text, 'typed');
  }

  // Screens that take a typed line.
  static const _textScreens = {'1', '2', '3'};

  static const _screenWords = <String, List<String>>{
    '1': ['клод', 'клауд', 'claude'],
    '2': ['мать', 'мама', 'mother', 'мазер'],
    '3': ['ютуб', 'youtube', 'медиа', 'media'],
    '4': ['настройк', 'конфиг', 'config'],
    '5': ['мультфильм', 'мультик', 'cartoon'],
  };

  static bool _hasAny(String s, List<String> words) =>
      words.any((w) => s.contains(w));

  /// Routes a spoken or typed phrase: short phrases are commands,
  /// everything else is a line for Claude, Mother or the MEDIA search.
  String _utteranceSrc = '?';
  int _saySeq = 0;
  String _lastSaid = '';
  DateTime _lastSaidAt = DateTime.fromMillisecondsSinceEpoch(0);

  void _handleUtterance(String raw, String src) {
    _utteranceSrc = src;
    final text = raw.trim();
    final s = text.toLowerCase();
    final words = s.split(RegExp(r'\s+'));
    final short = words.length <= 3;

    // Transport
    if (short) {
      if (_hasAny(s, ['следующ', 'дальше', 'пропусти', 'next'])) {
        _voice('NEXT', () => _loopStep(1));
        return;
      }
      if (_hasAny(s, ['предыдущ', 'назад', 'previous'])) {
        _voice('PREVIOUS', () => _loopStep(-1));
        return;
      }
      if (_hasAny(s, ['пауза', 'стоп', 'продолж', 'пуск', 'pause', 'stop', 'play'])) {
        _voice('PAUSE', _togglePause);
        return;
      }
      if (_hasAny(s, ['громче', 'louder', 'volume up'])) {
        _voice('VOLUME UP', () => _volumeChange(0.2));
        return;
      }
      if (_hasAny(s, ['тише', 'quieter', 'volume down'])) {
        _voice('VOLUME DOWN', () => _volumeChange(-0.2));
        return;
      }
      // Screen switch: "мультфильмы", "включи клода", "mother"
      for (final e in _screenWords.entries) {
        if (_hasAny(s, e.value)) {
          _voice('SCREEN ${e.key}', () => _switchScreen(e.key));
          return;
        }
      }
    }

    // YouTube search: "найди ...", "поищи ...", "включи видео ..."
    for (final prefix in ['найди ', 'поищи ', 'включи видео ', 'видео ', 'search ']) {
      if (s.startsWith(prefix)) {
        _voice('SEARCH', () => _say('3', text.substring(prefix.length)));
        return;
      }
    }

    // Addressed line: "мама, где Эш" / "клод, ..." goes to that screen
    String? target;
    final first = words.first.replaceAll(RegExp(r'[^\wа-яё]'), '');
    if (_hasAny(first, _screenWords['2']!)) target = '2';
    if (_hasAny(first, _screenWords['1']!)) target = '1';
    // Otherwise whatever text screen is on; Mother when none is
    target ??= _textScreens.contains(_activeScreen) ? _activeScreen : '2';
    _voice('TO ${_screenLabel(target)}', () => _say(target!, text));
  }

  String _screenLabel(String key) {
    for (final s in _screens) {
      if (s['key'] == key) return s['name']!;
    }
    return key;
  }

  void _voice(String label, VoidCallback action) {
    setState(() => _voiceNote = label);
    action();
  }

  Future<void> _say(String key, String text) async {
    final now = DateTime.now();
    final stamp = '$key|$text';
    if (stamp == _lastSaid &&
        now.difference(_lastSaidAt) < const Duration(seconds: 15)) {
      setState(() => _voiceNote = 'DUPLICATE SKIPPED (${_utteranceSrc})');
      return;
    }
    _lastSaid = stamp;
    _lastSaidAt = now;
    _saySeq++;
    await _postCommand('/say', {
      'key': key,
      'text': text,
      'src': _utteranceSrc,
      'n': _saySeq,
    });
    if (mounted) setState(() => _sayController.text = '');
  }

  // ─── Share intent ──────────────────────────────────────────

  void _listenShare() {
    // Handle share when app is already running
    _shareSub = ReceiveSharingIntent.instance.getMediaStream().listen(
      (List<SharedMediaFile> files) {
        _handleShared(files);
      },
    );

    // Handle share that launched the app
    ReceiveSharingIntent.instance.getInitialMedia().then((files) {
      _handleShared(files);
    });
  }

  void _handleShared(List<SharedMediaFile> files) {
    for (final file in files) {
      final text = file.path; // For text shares, path contains the text
      if (text.contains('youtube.com') || text.contains('youtu.be')) {
        _sendUrl(text);
        return;
      }
    }
  }

  // ─── UI helpers ────────────────────────────────────────────

  void _showSnack(String msg) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg, style: const TextStyle(color: _green, fontFamily: 'monospace')),
        backgroundColor: Colors.black,
        duration: const Duration(seconds: 2),
      ),
    );
  }

  Widget _controlBtn(IconData icon, VoidCallback onPressed, {double size = 36}) {
    return IconButton(
      icon: Icon(icon, color: _green, size: size),
      onPressed: onPressed,
      splashRadius: size * 0.6,
    );
  }

  Widget _screenBtn(String key, String name) {
    final active = key == _activeScreen;
    return OutlinedButton(
      onPressed: () => _switchScreen(key),
      style: OutlinedButton.styleFrom(
        foregroundColor: active ? Colors.black : _green,
        backgroundColor: active ? _green : Colors.transparent,
        side: BorderSide(color: active ? _green : _dim),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        shape: const RoundedRectangleBorder(),
      ),
      child: Text('$key:$name',
          style: const TextStyle(fontFamily: 'monospace', fontSize: 12)),
    );
  }

  Widget _cartoonList() {
    // Playlist order is shuffled on the device; show it alphabetically.
    final order = List<int>.generate(_loopFiles.length, (i) => i)
      ..sort((a, b) => _loopFiles[a].compareTo(_loopFiles[b]));
    return Container(
      decoration: BoxDecoration(border: Border.all(color: _dim)),
      child: ListView.builder(
        itemCount: order.length,
        itemBuilder: (context, row) {
          final i = order[row];
          final current = i == _loopIndex;
          return InkWell(
            onTap: () => _loopPlay(i),
            child: Container(
              color: current ? _dim.withAlpha(90) : Colors.transparent,
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Text(
                (current ? '> ' : '  ') + _loopFiles[i],
                style: TextStyle(
                  color: current ? _green : _dim,
                  fontFamily: 'monospace',
                  fontSize: 13,
                ),
              ),
            ),
          );
        },
      ),
    );
  }

  // ─── Build ─────────────────────────────────────────────────

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Padding(
          padding: const EdgeInsets.all(24),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const SizedBox(height: 8),
              // Title
              const Text(
                'NOSTROMO REMOTE $_appVersion',
                style: TextStyle(
                  color: _green,
                  fontSize: 24,
                  fontFamily: 'monospace',
                  fontWeight: FontWeight.bold,
                ),
              ),
              const SizedBox(height: 4),
              const Text(
                'WEYLAND-YUTANI CORP.',
                style: TextStyle(color: _dim, fontSize: 12, fontFamily: 'monospace'),
              ),
              const SizedBox(height: 12),

              // Host input
              const Text(
                'NOSTROMO ADDRESS:',
                style: TextStyle(color: _dim, fontSize: 12, fontFamily: 'monospace'),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _hostController,
                      style: const TextStyle(color: _green, fontFamily: 'monospace'),
                      decoration: InputDecoration(
                        hintText: 'palm.local or 192.168.1.x',
                        hintStyle: const TextStyle(color: _dim),
                        enabledBorder: const OutlineInputBorder(
                          borderSide: BorderSide(color: _dim),
                        ),
                        focusedBorder: const OutlineInputBorder(
                          borderSide: BorderSide(color: _green),
                        ),
                        contentPadding: const EdgeInsets.symmetric(
                          horizontal: 12,
                          vertical: 8,
                        ),
                      ),
                      onSubmitted: (_) => _saveHost(),
                    ),
                  ),
                  const SizedBox(width: 12),
                  ElevatedButton(
                    onPressed: _saveHost,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: _dim,
                      foregroundColor: Colors.black,
                      padding: const EdgeInsets.symmetric(
                        horizontal: 16,
                        vertical: 12,
                      ),
                    ),
                    child: const Text('LINK', style: TextStyle(fontFamily: 'monospace')),
                  ),
                ],
              ),

              const SizedBox(height: 12),

              // Status
              Container(
                width: double.infinity,
                padding: const EdgeInsets.all(16),
                decoration: BoxDecoration(
                  border: Border.all(color: _connected ? _green : _dim),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Icon(
                          _connected ? Icons.link : Icons.link_off,
                          color: _connected ? _green : _dim,
                          size: 16,
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Text(
                            _status,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: TextStyle(
                              color: _connected ? _green : _dim,
                              fontFamily: 'monospace',
                              fontSize: 14,
                            ),
                          ),
                        ),
                      ],
                    ),
                    if (_lastSent.isNotEmpty) ...[
                      const SizedBox(height: 8),
                      Text(
                        'LAST: ${_lastSent.length > 40 ? '${_lastSent.substring(0, 40)}...' : _lastSent}',
                        style: const TextStyle(
                          color: _dim,
                          fontFamily: 'monospace',
                          fontSize: 11,
                        ),
                      ),
                    ],
                  ],
                ),
              ),

              const SizedBox(height: 16),

              // Screen selector (same as Ctrl+1..5 on the device)
              if (_connected && _screens.isNotEmpty) ...[
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: [
                    for (final s in _screens) _screenBtn(s['key']!, s['name']!),
                  ],
                ),
                const SizedBox(height: 16),
              ],

              // Voice / text line to Claude, Mother or MEDIA
              if (_connected) ...[
                Row(
                  children: [
                    IconButton(
                      icon: Icon(_listening ? Icons.mic : Icons.mic_none,
                          color: _listening ? Colors.redAccent : _green, size: 32),
                      onPressed: _toggleListen,
                    ),
                    Expanded(
                      child: TextField(
                        controller: _sayController,
                        style: const TextStyle(
                            color: _green, fontFamily: 'monospace', fontSize: 13),
                        decoration: InputDecoration(
                          hintText: _listening ? 'LISTENING...' : 'SAY OR TYPE',
                          hintStyle: const TextStyle(color: _dim),
                          isDense: true,
                          enabledBorder: const OutlineInputBorder(
                              borderSide: BorderSide(color: _dim)),
                          focusedBorder: const OutlineInputBorder(
                              borderSide: BorderSide(color: _green)),
                          contentPadding: const EdgeInsets.symmetric(
                              horizontal: 10, vertical: 8),
                        ),
                        onSubmitted: (_) => _sendTyped(),
                      ),
                    ),
                    IconButton(
                      icon: const Icon(Icons.send, color: _green, size: 24),
                      onPressed: _sendTyped,
                    ),
                    if (_speechOn != null)
                      GestureDetector(
                        onLongPress: _hush,   // cut the current utterance
                        child: IconButton(
                          tooltip: _speechOn! ? 'SPEECH ON (hold: hush)' : 'SPEECH OFF',
                          icon: Icon(
                              _speechOn!
                                  ? (_speaking ? Icons.record_voice_over : Icons.volume_up)
                                  : Icons.volume_off,
                              color: _speechOn! ? _green : _dim,
                              size: 24),
                          onPressed: _toggleSpeech,
                        ),
                      ),
                  ],
                ),
                if (_voiceNote.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(left: 12, top: 2),
                    child: Text(_voiceNote,
                        style: const TextStyle(
                            color: _dim, fontSize: 11, fontFamily: 'monospace')),
                  ),
                const SizedBox(height: 12),
              ],

              // CARTOONS: current title, prev / next
              if (_connected && _activeScreen == _loopKey) ...[
                Row(
                  children: [
                    _controlBtn(Icons.skip_previous, () => _loopStep(-1), size: 28),
                    Expanded(
                      child: Text(
                        _loopName.isEmpty ? '...' : _loopName,
                        textAlign: TextAlign.center,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(
                            color: _green, fontSize: 13, fontFamily: 'monospace'),
                      ),
                    ),
                    _controlBtn(Icons.skip_next, () => _loopStep(1), size: 28),
                  ],
                ),
                const SizedBox(height: 8),
              ],

              // Transport: MEDIA while a video plays, CARTOONS always
              if (_connected && _showTransport) ...[
                // Progress
                Text(
                  '${_fmtTime(_position)} / ${_fmtTime(_duration)}',
                  style: const TextStyle(color: _green, fontSize: 14, fontFamily: 'monospace'),
                ),
                const SizedBox(height: 8),
                if (_duration > 0)
                  LinearProgressIndicator(
                    value: _position / _duration,
                    backgroundColor: _dim.withAlpha(80),
                    valueColor: const AlwaysStoppedAnimation<Color>(_green),
                    minHeight: 3,
                  ),
                const SizedBox(height: 24),

                // Seek + Pause row
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    _controlBtn(Icons.replay_10, () => _seek(-10)),
                    const SizedBox(width: 24),
                    _controlBtn(
                      _paused ? Icons.play_arrow : Icons.pause,
                      _togglePause,
                      size: 48,
                    ),
                    const SizedBox(width: 24),
                    _controlBtn(Icons.forward_10, () => _seek(10)),
                    if (_activeScreen == _mediaKey) ...[
                      const SizedBox(width: 24),
                      _controlBtn(Icons.stop, _stop),
                    ],
                  ],
                ),
                const SizedBox(height: 24),

                // Volume row
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    _controlBtn(Icons.volume_down, () => _volumeChange(-0.1)),
                    const SizedBox(width: 16),
                    Text(
                      _muted ? 'MUTE' : 'VOL $_volume%',
                      style: const TextStyle(color: _dim, fontSize: 14, fontFamily: 'monospace'),
                    ),
                    const SizedBox(width: 16),
                    _controlBtn(Icons.volume_up, () => _volumeChange(0.1)),
                  ],
                ),
              ],

              if (_connected && _activeScreen == _loopKey && _loopFiles.isNotEmpty)
                Expanded(child: _cartoonList())
              else if (_connected && _showMirror && _mirrorKey == _activeScreen)
                Expanded(child: _mirrorView())
              else ...[
                const Spacer(),
                // Instructions
                Text(
                  _connected && _playing
                      ? 'NOW PLAYING ON NOSTROMO'
                      : 'SHARE A YOUTUBE VIDEO FROM THE\nYOUTUBE APP TO SEND IT TO NOSTROMO.',
                  style: const TextStyle(color: _dim, fontSize: 12, fontFamily: 'monospace'),
                ),
              ],
              const SizedBox(height: 20),
            ],
          ),
        ),
      ),
    );
  }
}

