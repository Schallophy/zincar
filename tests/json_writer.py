"""Byte-exact #83 Writer comparison plus stream short-write/EINTR acceptance.

The frozen reference module lives in tests/fixtures/json_writer_ref.zcr.
Both writers run the same generated operation transcript and must produce
exactly the same bytes, errors and persisted byte counts.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
REF = ROOT / "tests/fixtures/json_writer_ref.zcr"

class Gen:
    def __init__(self, variant):
        self.v = variant
        self.old = variant == 'old'
        self.mod = 'jsonref' if self.old else 'json'
        self.lines = []
    def emit(self, line): self.lines.append(line)
    def state(self, name='ws'):
        if self.old:
            name = 'w'
            return ['    var __r = 0;', f'    var {name}_raw: [{self.mod}::WRITER_BYTES]u8 = [];',
                    f'    let {name} = {name}_raw[0..len({name}_raw)];']
        return ['    var __r = 0;', f'    var seen_b: [{self.mod}::WRITER_BITMAP_BYTES]u8 = [];',
                f'    var kind_b: [{self.mod}::WRITER_BITMAP_BYTES]u8 = [];',
                f'    var want_b: [{self.mod}::WRITER_BITMAP_BYTES]u8 = [];',
                f'    var {name} = {self.mod}::WriterState {{ used: 0, depth: 0, err: 0, flags: 0 }};',
                f'    let sh = seen_b[0..len(seen_b)];',
                f'    let kh = kind_b[0..len(kind_b)];',
                f'    let wh = want_b[0..len(want_b)];']
    def init_buf(self, out='out', pretty=0):
        if self.old:
            return [f'    __r = {self.mod}::writer_init_buffer(w, {out}, {pretty});']
        return [f'    __r = {self.mod}::writer_init_buffer(mut ws, sh, kh, wh, {out}, {pretty});']
    def init_stream(self, fd=1, out='out', pretty=0):
        if self.old:
            return [f'    __r = {self.mod}::writer_init_stream(w, {fd}, {out}, {pretty});']
        return [f'    __r = {self.mod}::writer_init_stream(mut ws, sh, kh, wh, {fd}, {out}, {pretty});']
    def call(self, name, args=''):
        if self.old:
            return f'    __r = {self.mod}::writer_{name}(w{(", " + args) if args else ""});'
        if args:
            return f'    __r = {self.mod}::writer_{name}(mut ws, sh, kh, wh, out, -1, {args});'
        return f'    __r = {self.mod}::writer_{name}(mut ws, sh, kh, wh, out, -1);'
    def call_stream(self, name, args=''):
        if self.old:
            return f'    __r = {self.mod}::writer_{name}(w{(", " + args) if args else ""});'
        if args:
            return f'    __r = {self.mod}::writer_{name}(mut ws, sh, kh, wh, out, 1, {args});'
        return f'    __r = {self.mod}::writer_{name}(mut ws, sh, kh, wh, out, 1);'
    def finish(self, out='out', fd=-1):
        if self.old:
            return f'    __r = {self.mod}::writer_finish(w);'
        return f'    __r = {self.mod}::writer_finish(mut ws, {out}, {fd});'
    def value(self, name):
        if self.old: return f'{self.mod}::writer_{name}(w)'
        return f'{self.mod}::writer_{name}(mut ws)'
    def write_value(self, out='out', fd=-1, src='src', v='val'):
        if self.old:
            return f'    __r = {self.mod}::write_value(w, {src}, {v});'
        return f'    __r = {self.mod}::write_value(mut ws, sh, kh, wh, {out}, {fd}, {src}, {v});'

def emit_helpers():
    return r'''
fn emit_num(v: i64) i64 {
    var b: [24]u8 = [];
    var i = 24;
    var x = v;
    var neg = 0;
    if (x < 0) { neg = 1; }
    while (x != 0) {
        var d = x % 10;
        if (d < 0) { d = 0 - d; }
        i = i - 1;
        b[i] = (48 + d).trunc_u8();
        x = x / 10;
    }
    if (i == 24) { i = 23; b[23] = 48; }
    if (neg != 0) { i = i - 1; b[i] = 45; }
    return write_view(1, b[i..24]);
}

fn emit_s(s: readonly u8[]) i64 { return write_view(1, s); }
fn emit_ws() i64 { return write_view(1, " "); }
fn emit_nl() i64 { return write_view(1, "\n"); }

fn report(name: readonly u8[], out: u8[], n: i64, code: i64, err: i64) i64 {
    emit_s(name); emit_s(" len="); emit_num(n);
    emit_s(" code="); emit_num(code); emit_s(" err="); emit_num(err);
    emit_s(" bytes=");
    if (n > 0) { write_view(1, out[0..n]); }
    emit_s("\n");
    return 0;
}
'''

def gen_program(variant):
    g = Gen(variant)
    mod = g.mod
    body = []
    body.append('use jsonref' if g.old else 'use std.json')
    body.append('use std.io')
    body.append(emit_helpers())
    # helper functions per case generated with own output buffer local? pass out slice in from main? easier each function has out: u8[]
    def add_fn(src): body.append(src)
    # construct doc function
    def doc_fn(name, pretty, stream_mode, scratch=False):
        L = []
        L.append(f'fn {name}(out: u8[]) i64 {{')
        L.extend(g.state())
        if stream_mode:
            L.extend(g.init_stream(1, 'out', pretty))
        else:
            L.extend(g.init_buf('out', pretty))
        call = (lambda n, a='': g.call_stream(n, a)) if stream_mode else (lambda n, a='': g.call(n, a))
        ops = []
        for line in [
            call('begin_object'), call('key', '"name"'),
            call('string', '"Doc \\x22quote\\x22 \\xe8\\xaf\\x8d \\xf0\\x9f\\x98\\x80"'),
            call('key', '"count"'), call('i64', '-1234567890'),
            call('key', '"ok"'), call('bool', '1'),
            call('key', '"items"'), call('begin_array'),
            call('i64', '0'), call('i64', '1'), call('i64', '-1'), call('i64', '42'), call('i64', '999999'),
            call('begin_object'), call('key', '"k"'), call('null'), call('end_object'), call('end_array'),
            call('key', '"num"'), call('number_raw', '"1.25e-3"'),
            call('key', '"big"'), call('i64', '0 - 9223372036854775807 - 1'),
            call('end_object'),
        ]: ops.append(line)
        if stream_mode:
            ops.append(f'    __r = {mod}::writer_finish(w);' if g.old else f'    __r = {mod}::writer_finish(mut ws, out, 1);')
        else:
            ops.append(g.finish('out', -1))
        L.append('    if (__r < 0) { return 81; }')
        L.extend(ops)
        if g.old:
            L.append(f'    let __n = {mod}::writer_used(w);')
            L.append(f'    let __e = {mod}::writer_error(w);')
        else:
            L.append(f'    let __n = {mod}::writer_used(mut ws);')
            L.append(f'    let __e = {mod}::writer_error(mut ws);')
        if stream_mode:
            L.append(f'    report("{name}", out, __n, __r, __e);')
        else:
            L.append(f'    report("{name}", out, __n, __r, __e);')
        L.append('    return 0;')
        L.append('}')
        add_fn('\n'.join(L))
    doc_fn('doc_compact', 0, False)
    doc_fn('doc_pretty', 1, False)
    doc_fn('doc_stream_13', 1, True)
    # deep construct
    for nm, pretty, depth in [('deep_compact',0,200), ('deep_pretty',1,80), ('deep_max',0,256)]:
        L=[f'fn {nm}(out: u8[]) i64 {{']
        L.extend(g.state()); L.extend(g.init_buf('out', pretty))
        L.append('    if (__r < 0) { return 81; }')
        L.append('    var d = 0;')
        L.append(f'    while (d < {depth}) {{')
        L.append(g.call('begin_array'))
        L.append('        if (__r < 0) { return 82; }')
        L.append('        d = d + 1;')
        L.append('    }')
        L.append(g.call('i64', '7'))
        L.append('    if (__r < 0) { return 83; }')
        L.append('    var e = 0;')
        L.append(f'    while (e < {depth}) {{')
        L.append(g.call('end_array'))
        L.append('        if (__r < 0) { return 84; }')
        L.append('        e = e + 1;')
        L.append('    }')
        L.append(g.finish('out', -1)); L.append('    if (__r < 0) { return 85; }')
        L.append(f'    let __n = {g.value("used")}; let __e = {g.value("error")};')
        L.append(f'    report("{nm}", out, __n, __r, __e); return 0;')
        L.append('}')
        add_fn('\n'.join(L))
    # error cases helper function generator taking ops list and pretty
    # We'll generate explicit functions for error/retry/stream/reeescape
    cases = []
    def mk_case(name, source, ops, pretty=0, stream=False, srcname='src'):
        L=[f'fn {name}(out: u8[]) i64 {{']
        if source:
            L.append(source)
        L.extend(g.state())
        if stream:
            L.extend(g.init_stream(1,'out',pretty))
        else:
            L.extend(g.init_buf('out',pretty))
        L.append('    if (__r < 0) { report("'+name+'_init", out, 0, __r, 99); return 0; }')
        L.extend(ops)
        L.append(f'    let __n = {g.value("used")}; let __e = {g.value("error")};')
        L.append(f'    report("{name}", out, __n, __r, __e); return 0;')
        L.append('}')
        add_fn('\n'.join(L))
        cases.append(name)
    def res(v): return g.call(v[0], v[1]) if isinstance(v, tuple) else g.call(v)
    # error structure cases with partial bytes
    mk_case('err_end_mismatch', None, [g.call('begin_array'), g.call('end_object')])
    mk_case('err_key_outside', None, [g.call('key', '"x"')])
    mk_case('err_bad_utf8', '    var bad: [1]u8 = []; bad[0] = 255;', [g.call('string','bad')])
    mk_case('err_bad_number', None, [g.call('number_raw','"01"')])
    mk_case('err_double_root', None, [g.call('i64','1'), g.call('i64','2')])
    mk_case('err_dup_key', None, [g.call('begin_object'), g.call('key','"a"'), g.call('key','"b"')])
    mk_case('err_no_key', None, [g.call('begin_object'), g.call('null')])
    mk_case('err_unfinished', None, [g.call('begin_array'), g.finish('out',-1)], )
    # append finish result manually? mk_case records __r from last op; okay
    # capacity overflow exact partial
    def cap_ops(n):
        return [g.call('string','"too long string here"')]
    # need small out: use out slice passed? mk_case uses out parameter could pass small subslice at call; we can instead special funcs
    for cap in (1,4,8,12,20):
        L=[f'fn cap_{cap}(out: u8[]) i64 {{']
        L.extend(g.state())
        L.extend(g.init_buf('out' if g.old else 'tmp[0..'+str(cap)+']',0) if not g.old else [f'    var tmp: [{cap}]u8 = [];',f'    let small = tmp[0..len(tmp)];',f'    __r = jsonref::writer_init_buffer(w, small, 0);'])
        # for old use small, new currently uses tmp? define tmp both
        L=[f'fn cap_{cap}(out: u8[]) i64 {{']
        L.append(f'    var tmp: [{cap}]u8 = [];')
        L.append(f'    let small = tmp[0..len(tmp)];')
        L.extend(g.state())
        if g.old:
            L.append(f'    __r = {mod}::writer_init_buffer(w, small, 0);')
        else:
            L.append(f'    __r = {mod}::writer_init_buffer(mut ws, sh, kh, wh, small, 0);')
        L.append('    if (__r < 0) { report("cap_'+str(cap)+'_init", small, 0, __r, 99); return 0; }')
        if g.old:
            L.append(f'    __r = {mod}::writer_string(w, "too long string here");')
        else:
            L.append(f'    __r = {mod}::writer_string(mut ws, sh, kh, wh, small, -1, "too long string here");')
        L.append(f'    let __n = {g.value("used")}; let __e = {g.value("error")};')
        L.append(f'    report("cap_{cap}", small, __n, __r, __e); return 0;')
        L.append('}')
        add_fn('\n'.join(L))
    # retry after error
    L=['fn retry_after_err(out: u8[]) i64 {']
    L.extend(g.state()); L.extend(g.init_buf('out',0)); L.append('    if (__r < 0) { return 81; }')
    L.append(g.call('begin_object')); L.append(g.call('key','"a"')); L.append(g.call('key','"b"'))
    L.append('    if (__r != 0 - 22) { return 82; }')
    L.append(f'    let u1 = {g.value("used")}; let e1 = {g.value("error")};')
    if g.old:
        L.append('    let r2 = jsonref::writer_init_buffer(w, out, 0);')
    else:
        L.append('    let r2 = json::writer_init_buffer(mut ws, sh, kh, wh, out, 0);')
    L.append('    if (r2 < 0) { return 83; }')
    L.append(g.call('i64','123'))
    L.append('    let e2 = ' + g.value('error') + ';')
    L.append(g.finish('out',-1))
    L.append(f'    let u2 = {g.value("used")};')
    L.append('    report("retry", out, u2, e1 + u1 * 100 + e2 * 10000 + __r * 1000000, 0); return 0;')
    L.append('}')
    add_fn('\n'.join(L))
    # write_value escaped / reescape sources
    srcs = {
      'wv_basic': '"{\\"s\\":\\"a\\\\u0041\\\\n\\\\\\"b\\\\\\"\\",\\"n\\":1.2300}"',
      'wv_escapes': '"[\\"\\\\/\\\\b\\\\f\\\\n\\\\r\\\\t\\\\u0000\\\\u001f\\\\u4e2d\\\\ud83d\\\\ude00 // \\\\uD834\\\\uDD1E\\"]"',
      'wv_raw_utf8': '"{\\"k\\":\\"\\xe4\\xb8\\xad\\xf0\\x9f\\x98\\x80\\"}"',
      'wv_compact_nested': '" [ { \\"a\\" : [ 1 , 2 , { \\"b\\" : null } ] } , true , false , -0.5e+2 ] "',
    }
    for nm, lit in srcs.items():
        L=[f'fn {nm}(out: u8[]) i64 {{']
        L.append(f'    let src: readonly u8[] = {lit};')
        L.append('    let val = ' + mod + '::parse(src);')
        L.append('    if (val.kind == 7) { return 90; }')
        L.extend(g.state())
        for p in (0,1):
            L.append(f'    if (out[0] == 12) {{ }}') if False else None
            # reinit each pretty into separate report? do two separate functions? easier reinit same and report twice with name suffix
            pass
        # just pretty 0 for now, pretty separate maybe
        L.extend(g.init_buf('out',0)); L.append('    if (__r < 0) { return 81; }')
        L.append(g.write_value('out', -1, 'src', 'val'))
        L.append('    let r1 = __r;')
        L.append('    let rfin = ' + (g.finish('out',-1).strip().replace('let __r = ','')) + ';' if False else '')
        if g.old:
            L.append('    let rf = jsonref::writer_finish(w);')
        else:
            L.append('    let rf = json::writer_finish(mut ws, out, -1);')
        L.append('    let n1 = ' + g.value('used') + '; let e1 = ' + g.value('error') + ';')
        L.append(f'    report("{nm}", out, n1, r1 * 100 + rf, e1);')
        # pretty
        if g.old:
            L.append('    let ri2 = jsonref::writer_init_buffer(w, out, 1);')
        else:
            L.append('    let ri2 = json::writer_init_buffer(mut ws, sh, kh, wh, out, 1);')
        L.append('    if (ri2 < 0) { return 82; }')
        L.append(g.write_value('out', -1, 'src', 'val'))
        L.append('    let r2 = __r;')
        if g.old:
            L.append('    let rf2 = jsonref::writer_finish(w);')
        else:
            L.append('    let rf2 = json::writer_finish(mut ws, out, -1);')
        L.append('    let n2 = ' + g.value('used') + '; let e2 = ' + g.value('error') + ';')
        L.append(f'    report("{nm}_pretty", out, n2, r2 * 100 + rf2, e2); return 0;')
        L.append('}')
        L=[x for x in L if x is not None]
        add_fn('\n'.join(L))
    # write_value invalid metadata / forged spans
    L=['fn wv_invalid(out: u8[]) i64 {']
    L.append('    let src: readonly u8[] = "[1, 2, 3]";')
    L.append('    let v = ' + mod + '::parse(src);')
    L.extend(g.state()); L.extend(g.init_buf('out',0)); L.append('    if (__r < 0) { return 81; }')
    # invalid kind
    L.append(f'    let bad1 = {mod}::Value {{ kind: 9, start: 0, end: 5, flags: 0 }};')
    L.append(g.write_value('out', -1, 'src', 'bad1'))
    L.append(f'    let u1 = {g.value("used")}; let e1 = {g.value("error")};')
    L.append(f'    report("wv_bad_kind", out, u1, __r, e1);')
    # invalid range
    L.append(f'    let bad2 = {mod}::Value {{ kind: 5, start: 2, end: 1, flags: 0 }};')
    L.append(g.write_value('out', -1, 'src', 'bad2'))
    L.append(f'    let u2 = {g.value("used")}; let e2 = {g.value("error")};')
    L.append(f'    report("wv_bad_range", out, u2, __r, e2);')
    # wrong first char
    L.append(f'    let bad3 = {mod}::Value {{ kind: 4, start: 0, end: 5, flags: 0 }};')
    L.append(g.write_value('out', -1, 'src', 'bad3'))
    L.append(f'    report("wv_bad_head", out, {g.value("used")}, __r, {g.value("error")});')
    # forged span trailing garbage (array span extended past value)
    L.append(f'    let bad4 = {mod}::Value {{ kind: 5, start: 0, end: 6, flags: 0 }};')
    # bad4 end=6 includes trailing? src "[1, 2, 3]" first value [1, 2]? no; make src2
    L.append('    let src2: readonly u8[] = "[1] junk";')
    L.append(f'    let bad5 = {mod}::Value {{ kind: 5, start: 0, end: 3, flags: 0 }};')
    L.append(g.write_value('out', -1, 'src2', 'bad5'))
    L.append(f'    report("wv_trailing", out, {g.value("used")}, __r, {g.value("error")});')
    # extended valid array span includes trailing junk after close: end=7 beyond? src2 len9; [1] junk; span 0..7 ends after 'ju'? scanner for array returns 3 !=7 -> w_fail after writing [1] -> sticky
    L.append(f'    let bad6 = {mod}::Value {{ kind: 5, start: 0, end: 7, flags: 0 }};')
    L.append(g.write_value('out', -1, 'src2', 'bad6'))
    L.append(f'    report("wv_end_extra", out, {g.value("used")}, __r, {g.value("error")});')
    # retry after that error via init
    L.append(f'    let rr = ' + (f'jsonref::writer_init_buffer(w, out, 0)' if g.old else 'json::writer_init_buffer(mut ws, sh, kh, wh, out, 0)') + ';')
    L.append(f'    report("wv_retry_init", out, 0, rr, 0);')
    L.append(g.call('i64','8'))
    L.append(f'    report("wv_retry_val", out, {g.value("used")}, __r, {g.value("error")});')
    L.append('    return 0;')
    L.append('}')
    add_fn('\n'.join(L))
    # Tiny-scratch stream cases and stream write errors.
    def stream_fn(name, scratch, pretty, ops):
        L = [f'fn {name}() i64 {{']
        L.append(f'    var scratch: [{scratch}]u8 = [];')
        L.append('    let out = scratch[0..len(scratch)];')
        L.extend(g.state())
        L.extend(g.init_stream(1, 'out', pretty))
        L.append('    if (__r < 0) { return 81; }')
        L.extend(ops)
        L.append(f'    let __n = {g.value("used")}; let __e = {g.value("error")};')
        L.append(f'    report("{name}", out, __n, __r, __e); return 0;')
        L.append('}')
        add_fn('\n'.join(L))
        stream_names.append(name)
    stream_names = []
    def st_ops(pretty_doc, write_value=False, src_lit=None):
        if write_value:
            R = [f'    let src: readonly u8[] = {src_lit};',
                 f'    let val = {mod}::parse(src);',
                 g.write_value('out', 1, 'src', 'val'),
                 '__r = ' + (f'{mod}::writer_finish(w);' if g.old else f'{mod}::writer_finish(mut ws, out, 1);')]
            return R
        C = lambda n, a='': g.call_stream(n, a)
        R = [C('begin_object'), C('key', '"a"'), C('string', '"x\\\"y\\\\z\\n\u4e2d"'),
             C('key', '"n"'), C('i64', '-7'), C('key', '"b"'), C('bool', '1'),
             C('end_object')]
        R.append('__r = ' + (f'{mod}::writer_finish(w);' if g.old else f'{mod}::writer_finish(mut ws, out, 1);'))
        return R
    for i, sc in enumerate((1, 2, 3, 4, 13, 64)):
        stream_fn(f'stream_compact_{sc}', sc, 0, st_ops(False))
        stream_fn(f'stream_pretty_{sc}', sc, 1, st_ops(False))
    wvlit = '"{ \\"s\\" : \\"a\\\\u0041\\\\n\\\\\\"b\\\\\\"\\" , \\"x\\" : [ 1 , 2 , 3 ] }"'
    for sc in (1, 3, 13):
        wvbody = [f'    let src: readonly u8[] = {wvlit};',
                  f'    let val = {mod}::parse(src);',
                  g.write_value('out', 1, 'src', 'val'),
                  '__r = ' + (f'{mod}::writer_finish(w);' if g.old else f'{mod}::writer_finish(mut ws, out, 1);')]
        stream_fn(f'stream_wv_{sc}', sc, 0, wvbody)
    # Stream flush to an invalid fd: error, partial bytes, sticky retry.
    for nm, fd in (('stream_bad_fd', 99999),):
        L = [f'fn {nm}() i64 {{', '    var scratch: [8]u8 = [];', '    let out = scratch[0..len(scratch)];']
        L.extend(g.state())
        L.append('__r = ' + (f'{mod}::writer_init_stream(w, {fd}, out, 0);' if g.old else f'{mod}::writer_init_stream(mut ws, sh, kh, wh, {fd}, out, 0);'))
        L.append('    if (__r < 0) { return 81; }')
        L.append(f'    __r = {mod}::writer_i64(w, 7);' if g.old else f'    __r = {mod}::writer_i64(mut ws, sh, kh, wh, out, {fd}, 7);')
        L.append('    let r1 = __r;')
        L.append('__r = ' + (f'{mod}::writer_finish(w);' if g.old else f'{mod}::writer_finish(mut ws, out, {fd});'))
        L.append('    let r2 = __r;')
        L.append(f'    let e2 = {g.value("error")};')
        if g.old:
            L.append('    let r3 = ' + f'{mod}::writer_i64(w, 9);')
        else:
            L.append(f'    let r3 = {mod}::writer_i64(mut ws, sh, kh, wh, out, {fd}, 9);')
        L.append(f'    let u3 = {g.value("used")};')
        L.append(f'    report("{nm}", out, u3, r1 * 1000000 + r2 * 1000 + r3, e2); return 0;')
        L.append('}')
        add_fn('\n'.join(L)); stream_names.append(nm)
    # main calls all
    mains = ['fn main() i64 {', '    var outbuf: [200000]u8 = [];', '    let out = outbuf[0..len(outbuf)];']
    for nm,args in [
        ('doc_compact','out'), ('doc_pretty','out'), ('doc_stream_13','out'),
        ('deep_compact','out'), ('deep_pretty','out'), ('deep_max','out'),
        ('err_end_mismatch','out'),('err_key_outside','out'),('err_bad_utf8','out'),
        ('err_bad_number','out'),('err_double_root','out'),('err_dup_key','out'),
        ('err_no_key','out'),('err_unfinished','out'),('retry_after_err','out'),
    ]:
        mains.append(f'    {nm}({args});')
    for cap in (1,4,8,12,20): mains.append(f'    cap_{cap}(out);')
    for nm in srcs: mains.append(f'    {nm}(out);')
    for nm in stream_names: mains.append(f'    {nm}();')
    mains.append('    wv_invalid(out);')
    mains.append('    return 0;')
    mains.append('}')
    add_fn('\n'.join(mains))
    return '\n'.join(body)

def build_program(work, variant):
    d = work / variant
    d.mkdir()
    if variant == "old":
        shutil.copyfile(REF, d / "jsonref.zcr")
    src = gen_program(variant)
    (d / "prog.zcr").write_text(src, encoding="utf-8")
    exe = d / "prog"
    module_flags = ["--module-source", str(d / "jsonref.zcr")] if variant == "old" else []
    p = subprocess.run([str(CLI), "build", str(d / "prog.zcr"), "--safe", "--opt",
                        *module_flags, "-o", str(exe)], cwd=ROOT, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError((variant, p.stderr[:3000].decode("utf-8", "replace")))
    p = subprocess.run([str(exe)], cwd=d, capture_output=True, timeout=60)
    if p.returncode:
        raise AssertionError((variant, "run", p.returncode, p.stdout[-1000:], p.stderr[:1000]))
    return p.stdout


def check_reference(work):
    old = build_program(work, "old")
    new = build_program(work, "new")
    assert old == new, "#83 reference and migrated writer transcripts differ"
    for needle in (b'cap_8 len=8 code=-34 err=-34 bytes="too lon\n',
                   b'stream_bad_fd len=1',
                   b'wv_bad_kind len=0 code=-22 err=0',
                   b'wv_retry_val len=1 code=0 err=0'):
        assert needle in new, needle
    print("byte-exact #83 reference comparison PASS (%d transcript bytes)" % len(new))


ABI_SOURCE = r'''use std.json
export "C" fn z_stream_array(fd: i64) i64 {
    var scratch: [16384]u8 = [];
    var seen_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let out = scratch[0..len(scratch)];
    let seen = seen_b[0..len(seen_b)];
    let kind = kind_b[0..len(kind_b)];
    let want = want_b[0..len(want_b)];
    if (json::writer_init_stream(mut st, seen, kind, want, fd, out, 0) != 0) { return 1; }
    if (json::writer_begin_array(mut st, seen, kind, want, out, fd) != 0) { return 2; }
    var i = 0;
    while (i < 20000) {
        if (json::writer_i64(mut st, seen, kind, want, out, fd, i) != 0) { return 3; }
        i = i + 1;
    }
    if (json::writer_end_array(mut st, seen, kind, want, out, fd) != 0) { return 4; }
    if (json::writer_finish(mut st, out, fd) != 0) { return 5; }
    return 0;
}
'''

ABI_HOST = r'''#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <string.h>
#include <sys/time.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

extern long long z_stream_array(long long fd);
static volatile sig_atomic_t hits;
static void on_alarm(int sig) { (void)sig; hits++; }

int main(void) {
    int p[2];
    if (pipe(p)) return 10;
    pid_t pid = fork();
    if (pid < 0) return 15;
    if (pid == 0) {
        close(p[1]);
        struct timespec ts = {0, 100000000L};
        nanosleep(&ts, 0);
        char buf[4096];
        ssize_t n = read(p[0], buf, 512);
        if (n <= 0) _exit(12);
        ssize_t off0 = 0;
        while (off0 < n) {
            ssize_t w = write(1, buf + off0, (size_t)(n - off0));
            if (w < 0) { if (errno == EINTR) continue; _exit(13); }
            off0 += w;
        }
        struct timespec hold = {0, 100000000L};
        nanosleep(&hold, 0);
        while ((n = read(p[0], buf, sizeof buf)) > 0) {
            ssize_t off = 0;
            while (off < n) {
                ssize_t w = write(1, buf + off, (size_t)(n - off));
                if (w < 0) {
                    if (errno == EINTR) continue;
                    _exit(11);
                }
                off += w;
            }
        }
        if (n < 0) _exit(12);
        _exit(0);
    }
    close(p[0]);
    struct sigaction sa;
    memset(&sa, 0, sizeof sa);
    sa.sa_handler = on_alarm;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    if (sigaction(SIGALRM, &sa, 0)) return 13;
    struct itimerval it;
    memset(&it, 0, sizeof it);
    it.it_value.tv_usec = 200;
    it.it_interval = it.it_value;
    if (setitimer(ITIMER_REAL, &it, 0)) return 14;
    long long r = z_stream_array(p[1]);
    memset(&it, 0, sizeof it);
    setitimer(ITIMER_REAL, &it, 0);
    close(p[1]);
    int st = 0;
    while (waitpid(pid, &st, 0) < 0) { if (errno != EINTR) return 16; }
    if (r != 0) return 20;
    if (hits == 0) return 21;
    if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) return 22;
    return 0;
}
'''


def check_signal_stream(work):
    if sys.platform == "win32":
        print("signal-interrupted stream test skipped on Windows")
        return
    clang = shutil.which("clang")
    if not clang:
        print("signal-interrupted stream test skipped: clang unavailable")
        return
    d = work / "signal"
    d.mkdir()
    (d / "abi.zcr").write_text(ABI_SOURCE, encoding="utf-8")
    (d / "host.c").write_text(ABI_HOST, encoding="utf-8")
    target = []
    cc_flags = []
    if sys.platform == "darwin":
        target = ["--target=macos-aarch64"]
        cc_flags = ["-target", "arm64-apple-macos14"]
    elif not (sys.platform.startswith("linux") and os.uname().machine in ("x86_64", "amd64")):
        print("signal-interrupted stream test skipped on this host")
        return
    p = subprocess.run([str(CLI), "emit-c-abi", str(d / "abi.zcr"), "--safe",
                        "--backend=llvm", *target], cwd=ROOT, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError(("emit-c-abi", p.stderr[:2000]))
    (d / "abi.ll").write_bytes(p.stdout)
    p = subprocess.run([clang, *cc_flags, "-O2", "-c", str(d / "abi.ll"),
                        "-o", str(d / "abi.o")], cwd=d, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError(("clang abi", p.stderr[:2000]))
    link_flags = ["-no-pie"] if sys.platform.startswith("linux") else []
    p = subprocess.run([clang, *cc_flags, "-std=c11", "-D_POSIX_C_SOURCE=200809L",
                        "-O2", *link_flags,
                        str(d / "host.c"), str(d / "abi.o"), "-o", str(d / "host")],
                       cwd=d, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError(("clang host", p.stderr[:2000]))
    p = subprocess.run([str(d / "host")], cwd=d, capture_output=True, timeout=30)
    if p.returncode:
        raise AssertionError(("signal harness", p.returncode, p.stderr[:1000]))
    want = b"[" + b",".join(str(i).encode() for i in range(20000)) + b"]"
    assert p.stdout == want, (len(p.stdout), len(want))
    print("signal-interrupted/short-write stream flush PASS (%d bytes)" % len(want))



OVERLAP_PROGRAM = r'''use std.json

fn fill_lit(dst: u8[], off: i64, lit: readonly u8[]) i64 {
    var i = 0;
    let n = len(lit);
    while (i < n) { dst[off + i] = lit[i]; i = i + 1; }
    return n;
}

fn fill_all(dst: u8[], v: i64) i64 {
    var i = 0;
    while (i < len(dst)) { dst[i] = v.trunc_u8(); i = i + 1; }
    return 0;
}

fn same_mut(a: readonly u8[], b: readonly u8[], n: i64) i64 {
    if (len(a) < n || len(b) < n) { return 0; }
    var i = 0;
    while (i < n) { if (a[i] != b[i]) { return 0; } i = i + 1; }
    return 1;
}

fn same_at(a: readonly u8[], ao: i64, b: readonly u8[], bo: i64, n: i64) i64 {
    if (ao < 0 || bo < 0 || ao + n > len(a) || bo + n > len(b)) { return 0; }
    var i = 0;
    while (i < n) { if (a[ao + i] != b[bo + i]) { return 0; } i = i + 1; }
    return 1;
}

fn copy_n(dst: u8[], src: readonly u8[], off: i64, n: i64) i64 {
    var i = 0;
    while (i < n) { dst[off + i] = src[i]; i = i + 1; }
    return 0;
}

fn write_doc(src: readonly u8[], out: u8[], flags: i64) i64 {
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 0 - 1; }
    let v = json::parse(src);
    if (v.kind == json::TYPE_ERROR) { return 0 - 2; }
    if (json::write_value(mut st, sh, kh, wh, out, -1, src, v) != 0) { return 0 - 3; }
    if (json::writer_finish(mut st, out, -1) != 0) { return 0 - 4; }
    return json::writer_used(mut st);
}

// Initialize a writer whose out/src overlap and verify write_value rejects
// atomically before any output or bitmap bytes change.
fn reject_write(buf: u8[], src_off: i64, src_len: i64,
                out_off: i64, out_len: i64, flags: i64, fd: i64) i64 {
    let src: readonly u8[] = buf[src_off..src_off + src_len];
    let v = json::parse(src);
    if (v.kind == json::TYPE_ERROR) { return 10; }
    if (len(buf) > 256) { return 11; }
    var guard: [256]u8 = [];
    copy_n(guard, buf, 0, len(buf));
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    let outv = buf[out_off..out_off + out_len];
    if (fd >= 0) {
        if (json::writer_init_stream(mut st, sh, kh, wh, fd, outv, flags) != 0) { return 12; }
    } else {
        if (json::writer_init_buffer(mut st, sh, kh, wh, outv, flags) != 0) { return 13; }
    }
    seen[0] = 171; kind[0] = 172; want[0] = 173;
    let r = json::write_value(mut st, sh, kh, wh, outv, fd, src, v);
    if (r != json::WRITER_ERROR_INVALID) { return 14; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 15; }
    if (json::writer_used(mut st) != 0) { return 16; }
    if (seen[0] != 171 || kind[0] != 172 || want[0] != 173) { return 17; }
    if (!same_mut(guard[0..len(buf)], buf, len(buf))) { return 18; }
    if (json::writer_finish(mut st, outv, fd) != json::WRITER_ERROR_INVALID) { return 19; }
    if (!same_mut(guard[0..len(buf)], buf, len(buf))) { return 20; }
    return 0;
}

fn reject_write_src_bitmap(buf: u8[], src_off: i64, src_len: i64, flags: i64) i64 {
    let src: readonly u8[] = buf[src_off..src_off + src_len];
    let v = json::parse(src);
    if (v.kind == json::TYPE_ERROR) { return 30; }
    if (len(buf) > 128) { return 31; }
    var kind_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_b: [json::WRITER_BITMAP_BYTES]u8 = [];
    var out_b: [128]u8 = [];
    fill_all(out_b, 170);
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let seen = buf[src_off..src_off + 32];
    let kh = kind_b[0..len(kind_b)];
    let wh = want_b[0..len(want_b)];
    let out = out_b[0..len(out_b)];
    if (json::writer_init_buffer(mut st, seen, kh, wh, out, flags) != 0) { return 32; }
    kind_b[0] = 172; want_b[0] = 173;
    var guard: [128]u8 = [];
    copy_n(guard, buf, 0, len(buf));
    let r = json::write_value(mut st, seen, kh, wh, out, -1, src, v);
    if (r != json::WRITER_ERROR_INVALID) { return 33; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID || json::writer_used(mut st) != 0) { return 34; }
    if (kind_b[0] != 172 || want_b[0] != 173) { return 35; }
    var i = 0;
    while (i < 128) { if (out_b[i] != 170) { return 36; } i = i + 1; }
    if (!same_mut(guard[0..len(buf)], buf, len(buf))) { return 37; }
    return 0;
}

fn reject_input_out(flags: i64, by_bitmap: i64) i64 {
    var buf: [128]u8 = [];
    fill_all(buf, 170);
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 40; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 41; }
    if (json::writer_string(mut st, sh, kh, wh, out, -1, "a") != 0) { return 42; }
    let before = json::writer_used(mut st);
    if (before <= 0 || before >= 120) { return 43; }
    buf[before] = 171;
    var s: readonly u8[] = out[0..3];
    if (by_bitmap != 0) { s = seen[0..3]; }
    if (json::writer_string(mut st, sh, kh, wh, out, -1, s) != json::WRITER_ERROR_INVALID) { return 44; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 45; }
    if (json::writer_used(mut st) != before || buf[before] != 171) { return 46; }
    if (flags != 0) {
        // The rejected separator/indent/quote write must not have landed.
        if (buf[before] != 171) { return 47; }
    }
    if (json::writer_finish(mut st, out, -1) != json::WRITER_ERROR_INVALID) { return 48; }
    if (buf[before] != 171) { return 49; }
    return 0;
}

fn reject_key_out(flags: i64, by_bitmap: i64) i64 {
    var buf: [128]u8 = [];
    fill_all(buf, 170);
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 50; }
    if (json::writer_begin_object(mut st, sh, kh, wh, out, -1) != 0) { return 51; }
    if (json::writer_key(mut st, sh, kh, wh, out, -1, "a") != 0) { return 52; }
    if (json::writer_i64(mut st, sh, kh, wh, out, -1, 1) != 0) { return 53; }
    let before = json::writer_used(mut st);
    buf[before] = 171;
    var k: readonly u8[] = out[0..2];
    if (by_bitmap != 0) { k = seen[0..2]; }
    if (json::writer_key(mut st, sh, kh, wh, out, -1, k) != json::WRITER_ERROR_INVALID) { return 54; }
    if (json::writer_used(mut st) != before || buf[before] != 171) { return 55; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 56; }
    return 0;
}

fn reject_raw_out(flags: i64, by_bitmap: i64) i64 {
    var buf: [128]u8 = [];
    fill_all(buf, 170);
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 60; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 61; }
    if (json::writer_i64(mut st, sh, kh, wh, out, -1, 7) != 0) { return 62; }
    let before = json::writer_used(mut st);
    buf[before] = 171;
    var raw: readonly u8[] = out[0..1];
    if (by_bitmap != 0) { raw = seen[0..1]; }
    if (json::writer_number_raw(mut st, sh, kh, wh, out, -1, raw) != json::WRITER_ERROR_INVALID) { return 63; }
    if (json::writer_used(mut st) != before || buf[before] != 171) { return 64; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 65; }
    return 0;
}

fn reject_verbatim_overlap(flags: i64, by_bitmap: i64) i64 {
    var buf: [128]u8 = [];
    fill_all(buf, 170);
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 70; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 71; }
    if (json::writer_string(mut st, sh, kh, wh, out, -1, "a") != 0) { return 72; }
    let before = json::writer_used(mut st);
    buf[before] = 171;
    var s: readonly u8[] = out[0..1];
    if (by_bitmap != 0) { s = seen[0..1]; }
    if (json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, s) != json::WRITER_ERROR_INVALID) { return 73; }
    if (json::writer_used(mut st) != before || buf[before] != 171) { return 74; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 75; }
    return 0;
}

fn check_verbatim_invalid() i64 {
    let quote: [3]u8 = [97, 34, 98];
    let slash: [3]u8 = [97, 92, 98];
    let ctrl: [3]u8 = [97, 1, 98];
    let bad8: [2]u8 = [192, 175];
    var k = 0;
    while (k < 4) {
        var buf: [64]u8 = [];
        fill_all(buf, 170);
        let out = buf[0..len(buf)];
        var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
        var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
        var want: [json::WRITER_BITMAP_BYTES]u8 = [];
        var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
        let sh = seen[0..len(seen)];
        let kh = kind[0..len(kind)];
        let wh = want[0..len(want)];
        if (json::writer_init_buffer(mut st, sh, kh, wh, out, json::WRITER_FLAG_PRETTY) != 0) { return 80; }
        if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 81; }
        if (json::writer_string(mut st, sh, kh, wh, out, -1, "a") != 0) { return 82; }
        let before = json::writer_used(mut st);
        buf[before] = 171;
        var r = 0;
        if (k == 0) { r = json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, quote); }
        if (k == 1) { r = json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, slash); }
        if (k == 2) { r = json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, ctrl); }
        if (k == 3) { r = json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, bad8); }
        var want_err = json::WRITER_ERROR_INVALID;
        if (k == 3) { want_err = json::WRITER_ERROR_UTF8; }
        if (r != want_err) { return 83; }
        if (json::writer_error(mut st) != want_err) { return 84; }
        if (json::writer_used(mut st) != before || buf[before] != 171) { return 85; }
        if (json::writer_null(mut st, sh, kh, wh, out, -1) != want_err) { return 86; }
        if (json::writer_used(mut st) != before || buf[before] != 171) { return 87; }
        k = k + 1;
    }
    return 0;
}

fn check_verbatim_timestamp() i64 {
    let stamp: readonly u8[] = "2026-12-16T07:39:56.956027+00:00";
    var buf: [128]u8 = [];
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, json::WRITER_FLAG_PRETTY) != 0) { return 90; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 91; }
    if (json::writer_string_verbatim(mut st, sh, kh, wh, out, -1, stamp) != 0) { return 92; }
    if (json::writer_end_array(mut st, sh, kh, wh, out, -1) != 0) { return 93; }
    if (json::writer_finish(mut st, out, -1) != 0) { return 94; }
    let n = json::writer_used(mut st);
    let exp: readonly u8[] = "[\n  \"2026-12-16T07:39:56.956027+00:00\"\n]";
    if (n != len(exp) || !same_mut(buf[0..n], exp, n)) { return 95; }
    return 0;
}

fn reject_init_alias(sel: i64) i64 {
    var back: [192]u8 = [];
    fill_all(back, 170);
    var outb: [64]u8 = [];
    fill_all(outb, 171);
    var seen_a: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind_a: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want_a: [json::WRITER_BITMAP_BYTES]u8 = [];
    fill_all(seen_a, 172);
    fill_all(kind_a, 173);
    fill_all(want_a, 174);
    var out2: [64]u8 = [];
    fill_all(out2, 175);
    var st = json::WriterState { used: 7, depth: 3, err: 0, flags: 5 };
    let bh = back[0..len(back)];
    let oo = outb[0..len(outb)];
    let oo2 = out2[0..len(out2)];
    let sa = seen_a[0..len(seen_a)];
    let ka = kind_a[0..len(kind_a)];
    let wa = want_a[0..len(want_a)];
    var r = 0;
    if (sel == 0) { r = json::writer_init_buffer(mut st, sa, sa, wa, oo, 0); }
    else if (sel == 1) { r = json::writer_init_buffer(mut st, sa, ka, sa, oo, 0); }
    else if (sel == 2) { r = json::writer_init_buffer(mut st, sa, ka, ka, oo, 0); }
    else if (sel == 3) { r = json::writer_init_buffer(mut st, bh[0..32], bh[16..48], wa, oo, 0); }
    else if (sel == 4) { r = json::writer_init_buffer(mut st, bh[0..32], ka, wa, bh[24..88], 0); }
    else if (sel == 5) { r = json::writer_init_buffer(mut st, sa, bh[40..72], wa, bh[24..88], 0); }
    else if (sel == 6) { r = json::writer_init_buffer(mut st, sa, ka, bh[48..80], bh[24..88], 0); }
    else { r = json::writer_init_stream(mut st, sa, ka, bh[48..80], 1, bh[24..88], 0); }
    if (r != json::WRITER_ERROR_INVALID) { return 100; }
    if (st.used != 7 || st.depth != 3 || st.err != 0 || st.flags != 5) { return 101; }
    var i = 0;
    while (i < 64) { if (outb[i] != 171 || out2[i] != 175) { return 102; } i = i + 1; }
    i = 0;
    while (i < 32) { if (seen_a[i] != 172 || kind_a[i] != 173 || want_a[i] != 174) { return 103; } i = i + 1; }
    i = 0;
    while (i < 192) { if (back[i] != 170) { return 104; } i = i + 1; }
    return 0;
}

fn check_swap_alias(sel: i64, flags: i64) i64 {
    var buf: [64]u8 = [];
    fill_all(buf, 170);
    let out = buf[0..len(buf)];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 110; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, -1) != 0) { return 111; }
    let before = json::writer_used(mut st);
    buf[before] = 171;
    var sc: [32]u8 = [];
    var kc: [32]u8 = [];
    var wc: [32]u8 = [];
    var i = 0;
    while (i < 32) { sc[i] = seen[i]; kc[i] = kind[i]; wc[i] = want[i]; i = i + 1; }
    var r = 0;
    if (sel == 0) { r = json::writer_i64(mut st, sh, sh, wh, out, -1, 5); }
    else if (sel == 1) { r = json::writer_i64(mut st, sh, kh, kh, out, -1, 5); }
    else if (sel == 2) { r = json::writer_i64(mut st, sh, kh, sh, out, -1, 5); }
    else if (sel == 3) { r = json::writer_i64(mut st, sh, kh, wh, sh, -1, 5); }
    else if (sel == 4) { r = json::writer_i64(mut st, sh, kh, wh, kh, -1, 5); }
    else { r = json::writer_i64(mut st, sh, kh, wh, wh, -1, 5); }
    if (r != json::WRITER_ERROR_INVALID) { return 112; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 113; }
    if (json::writer_used(mut st) != before || buf[before] != 171) { return 114; }
    i = 0;
    while (i < before) { if (buf[i] != 170 && buf[i] != 91 && buf[i] != 44 && buf[i] != 10 && buf[i] != 32) { return 115; } i = i + 1; }
    i = 0;
    while (i < 32) { if (seen[i] != sc[i] || kind[i] != kc[i] || want[i] != wc[i]) { return 116; } i = i + 1; }
    if (json::writer_finish(mut st, out, -1) != json::WRITER_ERROR_INVALID) { return 117; }
    return 0;
}

fn check_disjoint_all(src: readonly u8[], base: readonly u8[], nbase: i64, flags: i64) i64 {
    var big: [384]u8 = [];
    fill_all(big, 170);
    copy_n(big, src, 0, len(src));
    let s: readonly u8[] = big[0..len(src)];
    let out = big[0..len(big)][64..256];
    let sh = big[0..len(big)][256..288];
    let kh = big[0..len(big)][288..320];
    let wh = big[0..len(big)][320..352];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    if (json::writer_init_buffer(mut st, sh, kh, wh, out, flags) != 0) { return 120; }
    let v = json::parse(s);
    if (v.kind == json::TYPE_ERROR) { return 121; }
    if (json::write_value(mut st, sh, kh, wh, out, -1, s, v) != 0) { return 122; }
    if (json::writer_finish(mut st, out, -1) != 0) { return 123; }
    let n = json::writer_used(mut st);
    if (n != nbase) { return 124; }
    if (!same_at(big, 64, base, 0, n)) { return 125; }
    if (big[63] != 170 || big[64 + n] != 170 || big[255] != 170 || big[352] != 170) { return 126; }
    if (!same_at(big, 0, src, 0, len(src))) { return 127; }
    return 0;
}

fn stream_reject_swap(src: readonly u8[]) i64 {
    // Scratch has 4 bytes and overlaps source after the already-buffered prefix.
    var sbuf: [64]u8 = [];
    fill_all(sbuf, 170);
    let dn = len(src);
    if (2 + dn > len(sbuf)) { return 130; }
    copy_n(sbuf, src, 2, dn);
    let ovsrc: readonly u8[] = sbuf[2..2 + dn];
    let v = json::parse(ovsrc);
    if (v.kind == json::TYPE_ERROR) { return 131; }
    let out = sbuf[0..len(sbuf)][0..4];
    var seen: [json::WRITER_BITMAP_BYTES]u8 = [];
    var kind: [json::WRITER_BITMAP_BYTES]u8 = [];
    var want: [json::WRITER_BITMAP_BYTES]u8 = [];
    var st = json::WriterState { used: 0, depth: 0, err: 0, flags: 0 };
    let sh = seen[0..len(seen)];
    let kh = kind[0..len(kind)];
    let wh = want[0..len(want)];
    if (json::writer_init_stream(mut st, sh, kh, wh, 1, out, 0) != 0) { return 132; }
    if (json::writer_begin_array(mut st, sh, kh, wh, out, 1) != 0) { return 133; }
    if (json::writer_i64(mut st, sh, kh, wh, out, 1, 7) != 0) { return 134; }
    let before = json::writer_used(mut st);
    if (before != 2) { return 135; }
    var guard: [64]u8 = [];
    copy_n(guard, sbuf, 0, 64);
    let r = json::write_value(mut st, sh, kh, wh, out, 1, ovsrc, v);
    if (r != json::WRITER_ERROR_INVALID) { return 136; }
    if (json::writer_used(mut st) != before) { return 137; }
    if (json::writer_error(mut st) != json::WRITER_ERROR_INVALID) { return 138; }
    if (!same_mut(guard[0..64], sbuf, 64)) { return 139; }
    if (json::writer_finish(mut st, out, 1) != json::WRITER_ERROR_INVALID) { return 140; }
    if (!same_mut(guard[0..64], sbuf, 64)) { return 141; }
    return 0;
}

fn main() i64 {
    let doc: readonly u8[] = "{\"s\":\"a\\\"b\\\\c\",\"n\":12,\"a\":[true,false,null]}";
    var base0: [256]u8 = [];
    let n0 = write_doc(doc, base0, 0);
    if (n0 <= 0) { return 1; }
    var base1: [256]u8 = [];
    let n1 = write_doc(doc, base1, 1);
    if (n1 <= 0) { return 2; }

    // Supported: disjoint ranges in one backing array.
    var b1: [256]u8 = [];
    let dn = fill_lit(b1, 0, doc);
    let s1: readonly u8[] = b1[0..dn];
    let r1 = write_doc(s1, b1[128..256], 0);
    if (r1 != n0 || !same_at(b1, 128, base0, 0, n0) || !same_at(b1, 0, doc, 0, dn)) { return 3; }

    var b2: [256]u8 = [];
    fill_lit(b2, 128, doc);
    let s2: readonly u8[] = b2[128..128 + dn];
    let r2 = write_doc(s2, b2[0..128], 0);
    if (r2 != n0 || !same_at(b2, 0, base0, 0, n0) || !same_at(b2, 128, doc, 0, dn)) { return 4; }

    var b3: [256]u8 = [];
    fill_lit(b3, 0, doc);
    let s3: readonly u8[] = b3[0..dn];
    let r3 = write_doc(s3, b3[dn..dn + 128], 0);
    if (r3 != n0 || !same_at(b3, dn, base0, 0, n0)) { return 5; }

    var b4: [256]u8 = [];
    fill_lit(b4, 0, doc);
    let s4: readonly u8[] = b4[0..dn];
    let r4 = write_doc(s4, b4[128..256], 1);
    if (r4 != n1 || !same_at(b4, 128, base1, 0, n1)) { return 6; }

    if (check_disjoint_all(doc, base0[0..n0], n0, 0) != 0) { return 7; }
    if (check_disjoint_all(doc, base1[0..n1], n1, 1) != 0) { return 8; }

    // Rejected write_value layouts: same/shifted both directions/pretty/stream.
    var wb: [256]u8 = [];
    fill_lit(wb, 0, doc);
    if (reject_write(wb, 0, dn, 0, 256, 0, -1) != 0) { return 10; }
    if (reject_write(wb, 0, dn, 2, 64, 0, -1) != 0) { return 11; }
    if (reject_write(wb, 0, dn, 20, 128, 1, -1) != 0) { return 12; }
    if (reject_write(wb, 0, dn, 1, 200, 0, -1) != 0) { return 13; }
    var wb2: [256]u8 = [];
    fill_lit(wb2, 32, doc);
    if (reject_write(wb2, 32, dn, 0, 96, 0, -1) != 0) { return 14; }
    if (reject_write(wb2, 32, dn, 16, 96, 1, -1) != 0) { return 15; }
    // Stream: scratch overlapping source, tiny (4-byte) scratch, no stdout leak.
    var wb3: [256]u8 = [];
    fill_lit(wb3, 0, doc);
    if (reject_write(wb3, 0, dn, 0, 4, 0, 1) != 0) { return 16; }
    if (reject_write(wb3, 0, dn, 8, 4, 1, 1) != 0) { return 17; }

    // Source overlapping a bitmap is rejected too.
    var wb4: [128]u8 = [];
    fill_lit(wb4, 0, doc);
    var wb5: [128]u8 = [];
    fill_lit(wb5, 0, doc);
    if (reject_write_src_bitmap(wb4, 0, dn, 0) != 0) { return 18; }
    if (reject_write_src_bitmap(wb5, 0, dn, 1) != 0) { return 19; }

    // Rejected construct input overlaps: compact/pretty and out/bitmap aliases.
    var c = 0;
    while (c < 2) {
        if (reject_input_out(c, 0) != 0) { return 20 + c; }
        if (reject_input_out(c, 1) != 0) { return 22 + c; }
        if (reject_key_out(c, 0) != 0) { return 24 + c; }
        if (reject_key_out(c, 1) != 0) { return 26 + c; }
        if (reject_raw_out(c, 0) != 0) { return 28 + c; }
        if (reject_raw_out(c, 1) != 0) { return 30 + c; }
        if (reject_verbatim_overlap(c, 0) != 0) { return 32 + c; }
        if (reject_verbatim_overlap(c, 1) != 0) { return 34 + c; }
        c = c + 1;
    }

    if (check_verbatim_invalid() != 0) { return 36; }
    if (check_verbatim_timestamp() != 0) { return 37; }

    var k = 0;
    while (k < 8) {
        if (reject_init_alias(k) != 0) { return 40 + k; }
        k = k + 1;
    }
    k = 0;
    while (k < 6) {
        if (check_swap_alias(k, 0) != 0) { return 50 + k; }
        if (check_swap_alias(k, 1) != 0) { return 56 + k; }
        k = k + 1;
    }

    if (stream_reject_swap(doc) != 0) { return 62; }

    write_view(1, "overlap PASS\n");
    return 0;
}
'''


def check_overlap_contract(work):
    d = work / "overlap"
    d.mkdir()
    (d / "overlap.zcr").write_text(OVERLAP_PROGRAM, encoding="utf-8")
    exe = d / "overlap"
    p = subprocess.run([str(CLI), "build", str(d / "overlap.zcr"), "--safe", "--opt",
                        "-o", str(exe)], cwd=ROOT, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError(("overlap build", p.stderr[:3000].decode("utf-8", "replace")))
    p = subprocess.run([str(exe)], cwd=d, capture_output=True, timeout=60)
    if p.returncode != 0:
        raise AssertionError(("overlap contract", p.returncode, p.stdout[-200:], p.stderr[:1000]))
    assert p.stdout == b"overlap PASS\n", p.stdout[:1000]
    assert p.stderr == b"", p.stderr[:1000]
    print("overlap contract/bitmap alias regression PASS")


def main():
    with tempfile.TemporaryDirectory(prefix="zincar-json-writer-") as d:
        work = pathlib.Path(d)
        check_reference(work)
        check_overlap_contract(work)
        check_signal_stream(work)


if __name__ == "__main__":
    main()
