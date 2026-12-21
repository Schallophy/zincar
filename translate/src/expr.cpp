#include "ztr/translator.h"

#include <clang/AST/ExprConcepts.h>
#include <clang/AST/OperationKinds.h>
#include <clang/AST/Type.h>
#include <clang/Basic/TargetInfo.h>
#include <clang/Lex/Lexer.h>
#include <llvm/ADT/APInt.h>
#include <llvm/Support/raw_ostream.h>

#include <algorithm>
#include <cctype>
#include <climits>
#include <cstdint>
#include <fstream>
#include <functional>
#include <optional>
#include <sstream>

#ifndef ZTR_VERSION
#define ZTR_VERSION "0.1.0"
#endif

using namespace clang;

namespace ztr {

namespace {
std::string stripOuterParens(const std::string& s) {
    std::string t = s;
    while (t.size() >= 2 && t.front() == '(' && t.back() == ')') {
        // only strip if parentheses match across the full string
        int depth = 0; bool matched = true;
        for (size_t i = 0; i < t.size(); ++i) {
            if (t[i] == '(') ++depth;
            else if (t[i] == ')') { --depth; if (depth == 0 && i + 1 != t.size()) { matched = false; break; } }
        }
        if (!matched || depth != 0) break;
        t = t.substr(1, t.size() - 2);
    }
    return t;
}
bool isSimpleIdent(const std::string& s) {
    if (s.empty()) return false;
    if (!(std::isalpha(static_cast<unsigned char>(s[0])) || s[0] == '_')) return false;
    for (char c : s) if (!(std::isalnum(static_cast<unsigned char>(c)) || c == '_')) return false;
    return true;
}
bool isLiteralCode(const std::string& s) {
    if (s.empty()) return false;
    return isSimpleIdent(s) ? false : (std::isdigit(static_cast<unsigned char>(s[0])) || s[0] == '-');
}
bool hasOuterParens(const std::string& s) {
    return stripOuterParens(s) != s;
}
// Parse the positive decimal/hex literals produced by emitIntLiteral.
bool emittedLiteral(const std::string& s, long long& out) {
    if (s.empty()) return false;
    unsigned long long value = 0;
    if (s.size() > 2 && s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        for (size_t i = 2; i < s.size(); ++i) {
            char c = s[i];
            unsigned d;
            if (c >= '0' && c <= '9') d = static_cast<unsigned>(c - '0');
            else if (c >= 'a' && c <= 'f') d = static_cast<unsigned>(c - 'a' + 10);
            else if (c >= 'A' && c <= 'F') d = static_cast<unsigned>(c - 'A' + 10);
            else return false;
            if (value > (static_cast<unsigned long long>(LLONG_MAX) - d) / 16) return false;
            value = value * 16 + d;
        }
        out = static_cast<long long>(value);
        return true;
    }
    for (char c : s) {
        if (c < '0' || c > '9') return false;
        unsigned d = static_cast<unsigned>(c - '0');
        if (value > (static_cast<unsigned long long>(LLONG_MAX) - d) / 10) return false;
        value = value * 10 + d;
    }
    out = static_cast<long long>(value);
    return true;
}
bool literalFitsInt(IntInfo to, long long v) {
    if (v < 0) return false;
    if (to.bits >= 64) return true;
    unsigned long long uv = static_cast<unsigned long long>(v);
    if (to.isUnsigned) return uv <= ((1ULL << to.bits) - 1ULL);
    return uv <= ((1ULL << (to.bits - 1)) - 1ULL);
}
// Zincar accepts these integer conversions implicitly and losslessly.
bool implicitIntOk(IntInfo to, IntInfo from) {
    if (to.isBool || from.isBool) {
        if (to.isBool && from.isBool) return true;
        if (!to.isBool && from.isBool) return true;
        return false;
    }
    if (to.bits == from.bits && to.isUnsigned == from.isUnsigned) return true;
    if (!to.isUnsigned && !from.isUnsigned) return to.bits >= from.bits;
    if (to.isUnsigned && from.isUnsigned) return to.bits >= from.bits;
    if (!to.isUnsigned && from.isUnsigned) return to.bits > from.bits;
    return false;
}
std::string truncateConversion(const std::string& code, const std::string& zt) {
    std::string base = (isSimpleIdent(code) || hasOuterParens(code)) ? code : "(" + code + ")";
    return base + ".trunc_" + zt + "()";
}
std::string booleanConversion(const std::string& code) {
    if (isSimpleIdent(code) || hasOuterParens(code)) return "(" + code + " != 0)";
    return "((" + code + ") != 0)";
}
bool numericCode(const std::string& code) {
    long long v = 0;
    if (emittedLiteral(code, v)) return true;
    if (code.size() > 1 && code[0] == '-' ) {
        for (size_t i = 1; i < code.size(); ++i)
            if (code[i] < '0' || code[i] > '9') return false;
        return true;
    }
    return false;
}
// True when base is one postfix/primary expression (so a trailing method
// call on base applies to the whole expression, not just a suboperand).
bool wholePostfixBase(const std::string& base) {
    if (base.empty()) return false;
    int depth = 0;
    for (char c : base) {
        if (c == '(' || c == '[') { ++depth; continue; }
        if (c == ')' || c == ']') { if (--depth < 0) return false; continue; }
        if (depth == 0) {
            if (c == ' ' || c == '\t' || c == '+' || c == '-' || c == '*' ||
                c == '/' || c == '%' || c == '&' || c == '|' || c == '^' ||
                c == '<' || c == '>' || c == '=' || c == '!' || c == '?' ||
                c == ',' || c == ';') return false;
        }
    }
    return depth == 0;
}
// Inside a bit-preserving narrow operation (+,-,*,&,|,^) followed by a final
// truncation to the same width, an operand's own top-level truncation is
// redundant modulo 2^N.
std::string stripWholeTrunc(const std::string& code, const std::string& zt) {
    const std::string suffix = ".trunc_" + zt + "()";
    std::string t = code;
    while (t.size() > suffix.size() &&
           t.compare(t.size() - suffix.size(), suffix.size(), suffix) == 0) {
        std::string base = t.substr(0, t.size() - suffix.size());
        if (!wholePostfixBase(base)) break;
        t = base;
    }
    return t;
}
} // namespace

std::string Translator::emitBitPattern(unsigned long long bits) const {
    int64_t sv = static_cast<int64_t>(bits);
    if (sv >= 0) return std::to_string(sv);
    if (sv == INT64_MIN) return "(0 - 9223372036854775807 - 1)";
    // magnitude fits signed i64
    unsigned long long mag = 0ULL - bits;
    return "(0 - " + std::to_string(mag) + ")";
}

std::string Translator::emitIntLiteral(const IntegerLiteral* il) const {
    llvm::APInt ap = il->getValue();
    uint64_t raw = ap.getZExtValue();
    // Try to preserve the source hex spelling when it is directly representable
    // as a positive signed i64 literal in Zincar.
    if (SM) {
        bool invalid = false;
        llvm::StringRef text = Lexer::getSourceText(
            CharSourceRange::getTokenRange(il->getSourceRange()), *SM, Ctx->getLangOpts(), &invalid);
        if (!invalid && !text.empty()) {
            std::string t = text.str();
            while (!t.empty() && (t.back() == 'u' || t.back() == 'U' || t.back() == 'l' || t.back() == 'L')) t.pop_back();
            if (t.size() > 2 && t[0] == '0' && (t[1] == 'x' || t[1] == 'X') && raw <= static_cast<uint64_t>(INT64_MAX)) {
                bool ok = true;
                for (size_t i = 2; i < t.size(); ++i) {
                    if (!std::isxdigit(static_cast<unsigned char>(t[i]))) { ok = false; break; }
                }
                if (ok) return t;
            }
        }
    }
    if (raw <= static_cast<uint64_t>(INT64_MAX)) return std::to_string(raw);
    return emitBitPattern(raw);
}

std::string Translator::escapeBytes(const std::string& s) const {
    std::ostringstream os;
    for (unsigned char c : s) {
        switch (c) {
            case '\\': os << "\\\\"; break;
            case '"': os << "\\\""; break;
            case '\n': os << "\\n"; break;
            case '\r': os << "\\r"; break;
            case '\t': os << "\\t"; break;
            default:
                if (c >= 32 && c < 127) os << static_cast<char>(c);
                else {
                    char buf[8];
                    std::snprintf(buf, sizeof(buf), "\\x%02x", c);
                    os << buf;
                }
        }
    }
    return os.str();
}

std::string Translator::emitStringLiteral(const StringLiteral* sl) const {
    std::string bytes = sl->getBytes().str();
    if (!bytes.empty() && bytes.back() == '\0') bytes.pop_back();
    return "\"" + escapeBytes(bytes) + "\"";
}

bool Translator::hasSideEffects(const Expr* e) const {
    if (!e) return false;
    return const_cast<Expr*>(e)->HasSideEffects(*Ctx, true);
}

bool Translator::tryEvalInt(const Expr* e, long long& out) const {
    if (!e) return false;
    Expr::EvalResult er;
    if (!const_cast<Expr*>(e)->EvaluateAsInt(er, *Ctx)) return false;
    if (!er.Val.isInt()) return false;
    llvm::APSInt res = er.Val.getInt();
    if (res.getBitWidth() > 64 && res.getActiveBits() > 64) return false;
    if (res.isSigned()) {
        out = res.getSExtValue();
    } else {
        out = static_cast<long long>(res.getZExtValue());
    }
    return true;
}

bool Translator::ensureConvertibleForCall(QualType from, QualType to, const SourceLocation& loc) {
    (void)from; (void)to; (void)loc;
    return true;
}

std::string Translator::convertTo(const Val& v, QualType to, std::vector<std::string>& pre,
                                  const SourceLocation& loc) {
    if (v.noCode) return v.code;
    if (to.isNull()) return v.code;
    QualType ct = to.getCanonicalType();
    QualType from = v.qt.isNull() ? ct : v.qt.getCanonicalType();
    if (ct->isVoidType()) return v.code;
    IntInfo toI, fromI;
    bool toInt = intInfo(ct, toI);
    bool fromInt = intInfo(from, fromI);
    bool toPtr = ct->isPointerType();
    bool fromPtr = from->isPointerType();
    if (toInt && fromInt) {
        if (toI.isBool && fromI.isBool) return v.code;
        if (!toI.isBool && fromI.isBool && !(toI.bits == 64 && toI.isUnsigned)) return v.code;
        bool same = !toI.isBool && !fromI.isBool &&
                    toI.bits == fromI.bits && toI.isUnsigned == fromI.isUnsigned;
        if (same) return v.code;
        if (!toI.isBool && !(toI.bits == 64 && toI.isUnsigned) && implicitIntOk(toI, fromI)) return v.code;
        if (!toI.isBool) {
            long long lit = 0;
            if (emittedLiteral(v.code, lit) && literalFitsInt(toI, lit)) return v.code;
        }
        if (toI.isBool) {
            return booleanConversion(v.code);
        }
        std::string zt = zincarIntType(ct);
        return truncateConversion(v.code, zt);
    }
    if (toPtr) {
        if (fromPtr) {
            std::string tz = zincarType(ct);
            std::string fz = zincarType(from);
            if (tz == fz) return v.code;
            std::string tmp = freshTemp("ptr");
            pre.push_back("let " + tmp + ": " + tz + " = " + v.code + ";");
            return tmp;
        }
        if (fromInt) {
            if (v.code == "0") return "0";
            std::string tz = zincarType(ct);
            std::string tmp = freshTemp("addr");
            pre.push_back("let " + tmp + ": u64 = " + v.code + ";");
            std::string tp = freshTemp("ptr");
            pre.push_back("let " + tp + ": " + tz + " = " + tmp + ";");
            return tp;
        }
        error(loc, "cannot convert non-integer/non-pointer value to pointer");
        return v.code;
    }
    if (toInt && fromPtr) {
        std::string raw = freshTemp("raw");
        pre.push_back("let " + raw + ": u64 = " + v.code + ";");
        if (toI.isBool) return booleanConversion(raw);
        std::string zt = zincarIntType(ct);
        if (toI.bits == 64) return raw;
        return truncateConversion(raw, zt);
    }
    if (ct->isRecordType() || ct->isArrayType()) {
        error(loc, "copying or converting aggregate values is not supported in v0.1");
        return v.code;
    }
    error(loc, "unsupported conversion from '" + from.getAsString() + "' to '" + ct.getAsString() + "'");
    return v.code;
}

Val Translator::emitLValue(const Expr* e, std::vector<std::string>& pre, bool stabilize) {
    if (!e) { errorNoLoc("missing lvalue expression"); return Val{"0", QualType()}; }
    e = e->IgnoreParens();
    // A cast can introduce a volatile access even when all declarations
    // have unqualified types. Don't lower it to an ordinary load/store.
    if (e->getType().isVolatileQualified()) {
        error(e->getExprLoc(), "access through a volatile lvalue is not supported");
        return Val{"0", e->getType()};
    }
    if (auto* ce = dyn_cast<ConstantExpr>(e)) return emitLValue(ce->getSubExpr(), pre, stabilize);
    if (auto* ew = dyn_cast<ExprWithCleanups>(e)) return emitLValue(ew->getSubExpr(), pre, stabilize);
    if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
        if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
            auto it = locals.find(localKey(vd));
            if (it != locals.end()) {
                const LocalInfo& info = it->second;
                if (info.isStruct) return Val{info.zname, vd->getType()};
                if (info.isArray) return Val{info.zname, vd->getType()};
                if (info.addressTaken) return Val{info.zname + "[0]", vd->getType()};
                return Val{info.zname, vd->getType()};
            }
            if (vd->getDeclContext()->isTranslationUnit()) {
                auto git = globalNames.find(vd);
                if (git == globalNames.end()) {
                    error(dr->getExprLoc(), "unregistered global variable '" + vd->getNameAsString() + "'");
                    return Val{"0", vd->getType()};
                }
                return Val{"self::" + git->second, vd->getType()};
            }
            error(dr->getExprLoc(), "reference to undeclared local variable '" + vd->getNameAsString() + "'");
            return Val{"0", vd->getType()};
        }
        error(dr->getExprLoc(), "expression is not an lvalue");
        return Val{"0", e->getType()};
    }
    if (auto* me = dyn_cast<MemberExpr>(e)) {
        auto* fd = dyn_cast<FieldDecl>(me->getMemberDecl());
        if (!fd) {
            error(me->getExprLoc(), "only named struct fields are supported");
            return Val{"0", me->getType()};
        }
        QualType baseType = me->getBase()->getType();
        std::string baseCode;
        if (me->isArrow()) {
            std::vector<std::string> bpre;
            Val bv = emitExpr(me->getBase(), bpre);
            if (!isPointerType(bv.qt)) {
                error(me->getExprLoc(), "member access through non-pointer base");
                return Val{"0", fd->getType()};
            }
            for (const auto& p : bpre) pre.push_back(p);
            baseCode = bv.code;
            if (stabilize || !isSimpleIdent(baseCode)) {
                std::string tmp = freshTemp("base");
                std::string zt = zincarType(bv.qt);
                pre.push_back("let " + tmp + ": " + zt + " = " + baseCode + ";");
                baseCode = tmp;
            }
        } else {
            // Base is a struct lvalue. Local structs are represented by their
            // Zincar struct-pointer storage; array subscripts dereference a
            // typed pointer and can be followed by .field directly.
            Val bv = emitLValue(me->getBase(), pre, stabilize);
            if (!bv.qt.isNull() && isRecordType(bv.qt)) {
                baseCode = bv.code;
            } else {
                error(me->getExprLoc(), "member access on unsupported base expression");
                return Val{"0", fd->getType()};
            }
        }
        std::string fname = fieldName(fd);
        std::string code = "(" + baseCode + ")." + fname;
        if (isSimpleIdent(baseCode)) code = baseCode + "." + fname;
        return Val{code, fd->getType()};
    }
    if (auto* ase = dyn_cast<ArraySubscriptExpr>(e)) {
        const Expr* base = ase->getBase();
        const Expr* idx = ase->getIdx();
        // Handle non-canonical i[p] spelling.
        if (!isPointerType(base->getType()) && isPointerType(idx->getType())) std::swap(base, idx);
        std::vector<std::string> bp, ip;
        Val bv = emitExpr(base, bp);
        Val iv = emitExpr(idx, ip);
        for (const auto& p : bp) pre.push_back(p);
        if (!isPointerType(bv.qt)) {
            error(ase->getExprLoc(), "subscripted value is not a pointer");
            return Val{"0", ase->getType()};
        }
        std::string bcode = bv.code;
        bool needTempBase = !isSimpleIdent(bcode) || !ip.empty() || stabilize;
        if (needTempBase) {
            std::string tmp = freshTemp("base");
            std::string zt = zincarType(bv.qt);
            pre.push_back("let " + tmp + ": " + zt + " = " + bcode + ";");
            bcode = tmp;
        }
        for (const auto& p : ip) pre.push_back(p);
        std::string icode = iv.code;
        if (!isSimpleIdent(icode) && !numericCode(icode)) {
            std::string itmp = freshTemp("idx");
            pre.push_back("let " + itmp + ": i64 = " + icode + ";");
            icode = itmp;
        }
        return Val{bcode + "[" + icode + "]", ase->getType()};
    }
    if (auto* uo = dyn_cast<UnaryOperator>(e)) {
        if (uo->getOpcode() == UO_Deref) {
            std::vector<std::string> bp;
            Val pv = emitExpr(uo->getSubExpr(), bp);
            for (const auto& p : bp) pre.push_back(p);
            QualType pt = pointeeOf(pv.qt);
            if (!isPointerType(pv.qt)) {
                error(uo->getExprLoc(), "cannot dereference non-pointer value");
                return Val{"0", uo->getType()};
            }
            std::string pcode = pv.code;
            if (!isSimpleIdent(pcode) || stabilize) {
                std::string tmp = freshTemp("ptr");
                std::string zt = zincarType(pv.qt);
                pre.push_back("let " + tmp + ": " + zt + " = " + pcode + ";");
                pcode = tmp;
            }
            if (isRecordType(pt)) return Val{pcode, pt};
            return Val{pcode + "[0]", pt};
        }
    }
    if (auto* il = dyn_cast<ImplicitCastExpr>(e)) {
        if (il->getCastKind() == CK_LValueToRValue) {
            // This is an rvalue, not assignable.
        }
    }
    error(e->getExprLoc(), std::string("unsupported lvalue expression: ") + e->getStmtClassName());
    return Val{"0", e->getType()};
}

std::string Translator::emitLValueAddress(const Expr* e, std::vector<std::string>& pre) {
    e = e->IgnoreParenImpCasts();
    if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
        if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
            auto it = locals.find(localKey(vd));
            if (it != locals.end()) {
                const LocalInfo& info = it->second;
                if (info.isStruct) return info.zname;
                if (info.addressTaken) return info.zname;
                if (info.isArray) {
                    // Address of an array object requires a pointer-to-array type,
                    // which Zincar does not express; &array[0] is supported via
                    // ArraySubscriptExpr below.
                    error(dr->getExprLoc(), "address of an array object is not supported; use &array[0]");
                    return "0";
                }
                error(dr->getExprLoc(), "internal: local variable address was not materialized");
                return "0";
            }
            if (vd->getDeclContext()->isTranslationUnit()) {
                error(dr->getExprLoc(), "address of a global variable is not supported by Zincar v0");
                return "0";
            }
            error(dr->getExprLoc(), "cannot take address of this declaration");
            return "0";
        }
    }
    if (auto* ase = dyn_cast<ArraySubscriptExpr>(e)) {
        const Expr* base = ase->getBase();
        const Expr* idx = ase->getIdx();
        if (!isPointerType(base->getType()) && isPointerType(idx->getType())) std::swap(base, idx);
        std::vector<std::string> bp, ip;
        Val bv = emitExpr(base, bp);
        Val iv = emitExpr(idx, ip);
        for (const auto& p : bp) pre.push_back(p);
        for (const auto& p : ip) pre.push_back(p);
        if (!isPointerType(bv.qt)) { error(ase->getExprLoc(), "subscripted value is not a pointer"); return "0"; }
        return emitPointerAdd(bv, iv, false, pre, ase->getExprLoc());
    }
    if (auto* me = dyn_cast<MemberExpr>(e)) {
        auto* fd = dyn_cast<FieldDecl>(me->getMemberDecl());
        if (!fd) { error(me->getExprLoc(), "unsupported member address"); return "0"; }
        const RecordDecl* rd = fd->getParent();
        const ASTRecordLayout& layout = Ctx->getASTRecordLayout(rd);
        unsigned long long offset = layout.getFieldOffset(fd->getFieldIndex()) / 8;
        std::vector<std::string> bp;
        std::string basePtr;
        if (me->isArrow()) {
            Val bv = emitExpr(me->getBase(), bp);
            basePtr = bv.code;
        } else {
            Val bv = emitLValue(me->getBase(), bp, true);
            basePtr = bv.code; // local struct storage pointer
        }
        for (const auto& p : bp) pre.push_back(p);
        std::string addr = basePtr;
        if (offset != 0) addr = "(" + basePtr + " + " + std::to_string(offset) + ")";
        std::string zt = trivialPointerType(fd->getType());
        std::string tmp = freshTemp("fieldp");
        if (!zt.empty()) pre.push_back("let " + tmp + ": " + zt + " = " + addr + ";");
        else {
            error(me->getExprLoc(), "unsupported field pointer type");
            return "0";
        }
        return tmp;
    }
    if (auto* uo = dyn_cast<UnaryOperator>(e)) {
        if (uo->getOpcode() == UO_Deref) {
            std::vector<std::string> bp;
            Val pv = emitExpr(uo->getSubExpr(), bp);
            for (const auto& p : bp) pre.push_back(p);
            return pv.code;
        }
    }
    error(e->getExprLoc(), std::string("cannot take address of expression: ") + e->getStmtClassName());
    return "0";
}

// Helper used above to write a pointer type for a field without going through
// value type restrictions.
std::string Translator::trivialPointerType(QualType qt) {
    return zincarPointerType(qt);
}

std::string Translator::emitCondition(const Expr* e, std::vector<std::string>& pre) {
    Val v = emitExpr(e, pre);
    if (v.noCode || v.code.empty()) return "0";
    if (!v.qt.isNull() && v.qt->isBooleanType()) return v.code;
    // C comparisons, logical operators and ! already yield 0/1; strip their
    // enclosing parentheses before putting them in an if/while condition.
    if (const auto* cmp = dyn_cast<BinaryOperator>(e->IgnoreParens())) {
        if ((cmp->isComparisonOp() || cmp->getOpcode() == BO_LAnd || cmp->getOpcode() == BO_LOr) &&
            v.code.front() == '(' && v.code.back() == ')')
            return v.code.substr(1, v.code.size() - 2);
    }
    if (const auto* uo = dyn_cast<UnaryOperator>(e->IgnoreParens())) {
        if (uo->getOpcode() == UO_LNot && v.code.front() == '(' && v.code.back() == ')')
            return v.code.substr(1, v.code.size() - 2);
    }
    return "(" + v.code + " != 0)";
}

std::string Translator::emitPointerAdd(const Val& ptrVal, const Val& idxVal, bool subtract,
                                       std::vector<std::string>& pre, const SourceLocation& loc) {
    (void)pre;
    if (!isPointerType(ptrVal.qt)) { error(loc, "pointer arithmetic on non-pointer"); return ptrVal.code; }
    QualType pt = pointeeOf(ptrVal.qt);
    if (pt->isVoidType()) { error(loc, "arithmetic on void* is not supported"); return ptrVal.code; }
    if (pt->isFunctionType()) { error(loc, "arithmetic on function pointer is not supported"); return ptrVal.code; }
    unsigned size = Ctx->getTypeSize(pt) / 8;
    std::string term = idxVal.code;
    if (size != 1) {
        term = "(" + term + " * " + std::to_string(size) + ")";
    }
    std::string p = ptrVal.code;
    if (!isSimpleIdent(p)) p = "(" + p + ")";
    return "(" + p + (subtract ? " - " : " + ") + term + ")";
}

std::string Translator::emitPointerDiff(const Val& lhs, const Val& rhs,
                                        std::vector<std::string>& pre, const SourceLocation& loc) {
    (void)pre;
    QualType pt = pointeeOf(lhs.qt);
    if (pt.isNull() || pt->isVoidType()) {
        error(loc, "pointer subtraction on void* is not supported");
        return "0";
    }
    unsigned size = Ctx->getTypeSize(pt) / 8;
    std::string l = lhs.code, r = rhs.code;
    if (!isSimpleIdent(l)) l = "(" + l + ")";
    if (!isSimpleIdent(r)) r = "(" + r + ")";
    std::string diff = "(" + l + " - " + r + ")";
    if (size == 1) return diff;
    return "(" + diff + " / " + std::to_string(size) + ")";
}

std::string Translator::emitShift(const BinaryOperator* bo, const Val& lhs, const Val& rhs,
                                  std::vector<std::string>& pre) {
    (void)pre;
    QualType rt = bo->getType();
    IntInfo ti;
    if (!intInfo(rt, ti)) { error(bo->getExprLoc(), "unsupported shift result type"); return lhs.code; }
    std::string l = lhs.code, r = rhs.code;
    if (bo->getOpcode() == BO_Shl || bo->getOpcode() == BO_Shr) {
        long long sh = 0;
        if (tryEvalInt(bo->getRHS(), sh) && sh >= 0 && sh < static_cast<long long>(ti.bits)) {
            r = std::to_string(sh);
        }
    }
    if (bo->getOpcode() == BO_Shl) {
        // Zincar >> is arithmetic; << is identical for signed and unsigned
        // 64-bit values, so no helper is needed for 64-bit unsigned left shifts.
        std::string expr = "(" + l + " << " + r + ")";
        if (ti.bits < 64) return truncateConversion(expr, zincarIntType(rt));
        if (ti.isUnsigned && numericCode(l)) return truncateConversion(expr, "u64");
        return expr;
    }
    // BO_Shr
    if (ti.bits == 64 && ti.isUnsigned) {
        long long sh = 0;
        if (tryEvalInt(bo->getRHS(), sh) && sh >= 0 && sh < 64) {
            if (sh == 0) return l;
            unsigned long long mask = (1ULL << (64 - sh)) - 1ULL;
            std::string masked = "((" + l + " >> " + std::to_string(sh) + ") & " + std::to_string(mask) + ")";
            if (numericCode(l)) return truncateConversion(masked, "u64");
            return masked;
        }
        if (numericCode(l)) return truncateConversion("ushr64(" + l + ", " + r + ")", "u64");
        return "ushr64(" + l + ", " + r + ")";
    }
    std::string expr = "(" + l + " >> " + r + ")";
    if (ti.bits < 64) return truncateConversion(expr, zincarIntType(rt));
    return expr;
}

std::string Translator::emitIntegerBinop(const BinaryOperator* bo, const Val& lhs, const Val& rhs,
                                         std::vector<std::string>& pre) {
    (void)pre;
    BinaryOperatorKind op = bo->getOpcode();
    QualType rt = bo->getType();
    IntInfo ti;
    if (!intInfo(rt, ti)) { error(bo->getExprLoc(), "unsupported arithmetic result type"); return lhs.code; }
    std::string l = lhs.code, r = rhs.code;
    auto wrap = [&](const std::string& expr) {
        if (ti.bits < 64) return truncateConversion(expr, zincarIntType(rt));
        if (ti.isUnsigned && numericCode(l) && numericCode(r))
            return truncateConversion(expr, "u64");
        return expr;
    };
    switch (op) {
        case BO_Add: case BO_Sub: case BO_Mul:
        case BO_And: case BO_Or: case BO_Xor: {
            if (ti.bits < 64) {
                std::string zt = zincarIntType(rt);
                std::string sl = stripWholeTrunc(l, zt);
                std::string sr = stripWholeTrunc(r, zt);
                const char* ops = " + ";
                if (op == BO_Sub) ops = " - ";
                else if (op == BO_Mul) ops = " * ";
                else if (op == BO_And) ops = " & ";
                else if (op == BO_Or) ops = " | ";
                else if (op == BO_Xor) ops = " ^ ";
                return truncateConversion("(" + sl + ops + sr + ")", zt);
            }
            const char* ops = " + ";
            if (op == BO_Sub) ops = " - ";
            else if (op == BO_Mul) ops = " * ";
            else if (op == BO_And) ops = " & ";
            else if (op == BO_Or) ops = " | ";
            else if (op == BO_Xor) ops = " ^ ";
            std::string expr = "(" + l + ops + r + ")";
            if (ti.isUnsigned && numericCode(l) && numericCode(r))
                return truncateConversion(expr, "u64");
            return expr;
        }
        case BO_Div:
        case BO_Rem: {
            bool isDiv = (op == BO_Div);
            if (ti.bits == 64 && ti.isUnsigned) {
                return std::string(isDiv ? "udiv64(" : "urem64(") + l + ", " + r + ")";
            }
            std::string expr = "(" + l + (isDiv ? " / " : " % ") + r + ")";
            if (ti.bits < 64) return wrap(expr);
            return expr;
        }
        default:
            error(bo->getExprLoc(), "unsupported binary operator");
            return "0";
    }
}

std::string Translator::emitComparison(const BinaryOperator* bo, const Val& lhs, const Val& rhs,
                                       std::vector<std::string>& pre) {
    (void)pre;
    BinaryOperatorKind op = bo->getOpcode();
    std::string opstr;
    switch (op) {
        case BO_EQ: opstr = "=="; break;
        case BO_NE: opstr = "!="; break;
        case BO_LT: opstr = "<"; break;
        case BO_LE: opstr = "<="; break;
        case BO_GT: opstr = ">"; break;
        case BO_GE: opstr = ">="; break;
        default: error(bo->getExprLoc(), "unsupported comparison operator"); return "0";
    }
    bool lhsPtr = isPointerType(lhs.qt) || (lhs.qt->isArrayType());
    bool rhsPtr = isPointerType(rhs.qt) || (rhs.qt->isArrayType());
    if (lhsPtr || rhsPtr) {
        std::string l = lhs.code, r = rhs.code;
        if (!isSimpleIdent(l) && !isLiteralCode(l) && !hasOuterParens(l)) l = "(" + l + ")";
        if (!isSimpleIdent(r) && !isLiteralCode(r) && !hasOuterParens(r)) r = "(" + r + ")";
        return "(" + l + " " + opstr + " " + r + ")";
    }
    IntInfo li, ri;
    QualType common = lhs.qt;
    if (!intInfo(common, li)) common = rhs.qt;
    intInfo(common, li);
    intInfo(rhs.qt, ri);
    std::string l = lhs.code, r = rhs.code;
    if (op == BO_EQ || op == BO_NE) {
        return "(" + l + " " + opstr + " " + r + ")";
    }
    // Zincar uses unsigned order when one operand is typed u64 and the other
    // is an unsigned scalar or a nonnegative literal. C's usual arithmetic
    // conversions ensure the translated operand text retains that type (or
    // the literal is nonnegative), so no temporary u64 locals are needed.
    return "(" + l + " " + opstr + " " + r + ")";
}

std::string Translator::emitUnary(const UnaryOperator* uo, std::vector<std::string>& pre) {
    QualType rt = uo->getType();
    IntInfo ti;
    std::vector<std::string> subPre;
    Val v = emitExpr(uo->getSubExpr(), subPre);
    for (const auto& p : subPre) pre.push_back(p);
    switch (uo->getOpcode()) {
        case UO_Minus: {
            if (!intInfo(rt, ti)) { error(uo->getExprLoc(), "unary minus on unsupported type"); return "0"; }
            std::string expr = "(0 - " + v.code + ")";
            if (ti.bits < 64) return truncateConversion(expr, zincarIntType(rt));
            if (ti.isUnsigned && numericCode(v.code)) return truncateConversion(expr, "u64");
            return expr;
        }
        case UO_Plus:
            return convertTo(v, rt, pre, uo->getExprLoc());
        case UO_Not: {
            if (!intInfo(rt, ti)) { error(uo->getExprLoc(), "bitwise not on unsupported type"); return "0"; }
            std::string expr = "(~(" + v.code + "))";
            if (ti.bits < 64) return truncateConversion(expr, zincarIntType(rt));
            if (ti.isUnsigned && numericCode(v.code)) return truncateConversion(expr, "u64");
            return expr;
        }
        case UO_LNot:
            return "((" + v.code + ") == 0)";
        default:
            error(uo->getExprLoc(), std::string("unsupported unary operator: ") + UnaryOperator::getOpcodeStr(uo->getOpcode()).str());
            return "0";
    }
}

std::string Translator::emitIncDec(const UnaryOperator* uo, std::vector<std::string>& pre,
                                   bool asStatement, SourceWriter::Assignment* assignment) {
    bool inc = (uo->getOpcode() == UO_PreInc || uo->getOpcode() == UO_PostInc);
    bool prefix = (uo->getOpcode() == UO_PreInc || uo->getOpcode() == UO_PreDec);
    const Expr* sub = uo->getSubExpr();
    Val lv = emitLValue(sub, pre, true);
    QualType qt = lv.qt.isNull() ? sub->getType() : lv.qt;
    std::string zt = zincarType(qt);
    if (zt.empty()) { error(uo->getExprLoc(), "unsupported operand type for ++/--"); return "0"; }
    bool isPtr = isPointerType(qt);
    unsigned ptrSize = 1;
    if (isPtr) {
        QualType pt = pointeeOf(qt);
        if (pt->isVoidType() || pt->isFunctionType()) {
            error(uo->getExprLoc(), "pointer increment/decrement on void/function pointer is not supported");
            return "0";
        }
        ptrSize = Ctx->getTypeSize(pt) / 8;
    }
    std::string op = inc ? " + " : " - ";
    auto computeNew = [&](const std::string& oldExpr) -> std::string {
        if (isPtr) {
            if (ptrSize == 1) return oldExpr + op + "1";
            return oldExpr + op + std::to_string(ptrSize);
        }
        std::string expr = oldExpr + op + "1";
        IntInfo ii;
        if (intInfo(qt, ii)) {
            if (ii.isBool) return booleanConversion(expr);
            if (ii.bits < 64) return truncateConversion(expr, zincarIntType(qt));
        }
        return expr;
    };
    if (asStatement) {
        std::string old = lv.code;
        std::string nw = computeNew(old);
        if (isPtr || !isSimpleIdent(lv.code)) {
            std::string tmp = freshTemp("old");
            pre.push_back("let " + tmp + ": " + zt + " = " + lv.code + ";");
            nw = computeNew(tmp);
        }
        SourceWriter::Assignment update{lv.code, nw};
        if (assignment) *assignment = std::move(update);
        else pre.push_back(SourceWriter::assignment(update) + ";");
        return "";
    }
    if (prefix) {
        std::string tmpNew = freshTemp("next");
        pre.push_back("var " + tmpNew + ": " + zt + " = " + computeNew(lv.code) + ";");
        pre.push_back(lv.code + " = " + tmpNew + ";");
        return tmpNew;
    }
    std::string tmp = freshTemp("old");
    pre.push_back("let " + tmp + ": " + zt + " = " + lv.code + ";");
    std::string nw = computeNew(tmp);
    pre.push_back(lv.code + " = " + nw + ";");
    return tmp;
}

std::vector<Val> Translator::evalCallArgs(const CallExpr* ce, std::vector<std::string>& pre) {
    std::vector<Val> vals;
    const FunctionDecl* callee = ce->getDirectCallee();
    for (unsigned i = 0; i < ce->getNumArgs(); ++i) {
        const Expr* arg = ce->getArg(i);
        std::vector<std::string> apre;
        Val av = emitExpr(arg, apre);
        // Convert to the declared parameter type when available.
        const ParmVarDecl* pv = nullptr;
        if (callee && i < callee->getNumParams()) pv = callee->getParamDecl(i);
        if (pv) {
            std::string conv = convertTo(av, pv->getType(), apre, arg->getExprLoc());
            av.code = stripWholeParens(conv);
            av.qt = pv->getType();
        }
        if (!apre.empty()) {
            // Earlier arguments must be captured before this argument's side
            // effects execute (C leaves order unspecified; we choose left-to-right).
            for (Val& prev : vals) {
                if (prev.noCode || isLiteralCode(prev.code)) continue;
                std::string zt = zincarType(prev.qt);
                if (zt.empty()) continue;
                std::string tmp = freshTemp("arg");
                pre.push_back("let " + tmp + ": " + zt + " = " + prev.code + ";");
                prev.code = tmp;
            }
            for (const auto& p : apre) pre.push_back(p);
        }
        vals.push_back(av);
    }
    return vals;
}

std::string Translator::emitCall(const CallExpr* ce, std::vector<std::string>& pre) {
    const Expr* calleeExpr = ce->getCallee()->IgnoreParenImpCasts();
    const DeclRefExpr* dr = dyn_cast<DeclRefExpr>(calleeExpr);
    if (!dr) {
        error(ce->getExprLoc(), "indirect function calls (function pointers) are not supported");
        return "0";
    }
    const FunctionDecl* callee = dyn_cast<FunctionDecl>(dr->getDecl());
    if (!callee) {
        error(ce->getExprLoc(), "call target is not a function");
        return "0";
    }
    llvm::StringRef name = callee->getName();
    if (name == "__builtin_assume") {
        return ""; // assumption is dropped; its operand is not evaluated in Clang semantics
    }
    if (name == "__builtin_unreachable") {
        pre.push_back("panic(\"unreachable\");");
        return "";
    }
    if (name == "__builtin_expect") {
        if (ce->getNumArgs() < 1) return "0";
        std::vector<std::string> apre;
        Val av = emitExpr(ce->getArg(0), apre);
        for (const auto& p : apre) pre.push_back(p);
        return av.code;
    }
    if (name == "__builtin_constant_p") {
        long long cv = 0;
        bool isC = ce->getNumArgs() > 0 && ce->getArg(0)->isConstantInitializer(*Ctx, false);
        (void)cv;
        return isC ? "1" : "0";
    }
    if (name == "__builtin_assume_aligned") {
        if (ce->getNumArgs() < 1) return "0";
        std::vector<std::string> apre;
        Val av = emitExpr(ce->getArg(0), apre);
        for (const auto& p : apre) pre.push_back(p);
        return av.code;
    }
    llvm::StringRef helper;
    if (isKnownBuiltinName(name, helper)) {
        if (ce->getNumArgs() < 1) { error(ce->getExprLoc(), "builtin call has too few arguments"); return "0"; }
        std::vector<Val> args = evalCallArgs(ce, pre);
        std::string call = helperCall(helper.str()) + "(";
        for (size_t i = 0; i < args.size(); ++i) {
            if (i) call += ", ";
            call += args[i].code;
        }
        call += ")";
        return call;
    }
    const FunctionDecl* def = definitionOf(callee);
    if (!def) {
        if (isProjectDecl(callee) && !callee->hasBody()) {
            // declaration only: external function
        }
        error(ce->getExprLoc(), "call to external function '" + callee->getNameAsString() +
              "' is not supported (no definition is translated)");
        return "0";
    }
    if (callee->isVariadic()) {
        error(ce->getExprLoc(), "variadic function '" + callee->getNameAsString() + "' is not supported");
        return "0";
    }
    if (isRecordType(def->getReturnType())) {
        error(ce->getExprLoc(), "calling a function that returns a struct by value is not supported in v0.1");
        return "0";
    }
    for (const ParmVarDecl* pv : def->parameters()) {
        if (isRecordType(pv->getType())) {
            error(pv->getLocation(), "record parameters by value are not supported in v0.1");
        }
    }
    std::vector<Val> args = evalCallArgs(ce, pre);
    auto fit = funcNames.find(def);
    if (fit == funcNames.end()) {
        error(ce->getExprLoc(), "callee '" + callee->getNameAsString() + "' was not registered");
        return "0";
    }
    std::string call = "self::" + fit->second + "(";
    for (size_t i = 0; i < args.size(); ++i) {
        if (i) call += ", ";
        call += args[i].code;
    }
    call += ")";
    return call;
}

const VarDecl* Translator::smallMemcpyLocalTarget(const CallExpr* ce) const {
    const FunctionDecl* callee = ce ? ce->getDirectCallee() : nullptr;
    if (!callee) return nullptr;
    llvm::StringRef name = callee->getName();
    if (!(name == "memcpy" || name == "__builtin_memcpy")) return nullptr;
    if (ce->getNumArgs() != 3) return nullptr;
    long long size = 0;
    if (!tryEvalInt(ce->getArg(2), size)) return nullptr;
    if (size != 1 && size != 2 && size != 4 && size != 8) return nullptr;
    const Expr* dst = ce->getArg(0)->IgnoreParenImpCasts();
    while (auto* ew = dyn_cast<ExprWithCleanups>(dst)) dst = ew->getSubExpr()->IgnoreParenImpCasts();
    if (auto* cast = dyn_cast<CastExpr>(dst)) {
        if (cast->getCastKind() == CK_BitCast || cast->getCastKind() == CK_NoOp)
            dst = cast->getSubExpr()->IgnoreParenImpCasts();
    }
    const UnaryOperator* addr = dyn_cast<UnaryOperator>(dst);
    if (!addr || addr->getOpcode() != UO_AddrOf) return nullptr;
    const Expr* inner = addr->getSubExpr()->IgnoreParenImpCasts();
    const DeclRefExpr* dr = dyn_cast<DeclRefExpr>(inner);
    if (!dr) return nullptr;
    const VarDecl* vd = dyn_cast<VarDecl>(dr->getDecl());
    if (!vd) return nullptr;
    auto lit = locals.find(localKey(vd));
    if (lit == locals.end()) return nullptr;
    const LocalInfo& li = lit->second;
    if (li.isStruct || li.isArray) return nullptr;
    IntInfo vi;
    if (!intInfo(vd->getType(), vi)) return nullptr;
    if (static_cast<long long>(Ctx->getTypeSize(vd->getType()) / 8) != size) return nullptr;
    return vd;
}

bool Translator::tryEmitSmallMemcpyToLocal(const CallExpr* ce, std::vector<std::string>& pre) {
    const VarDecl* vd = smallMemcpyLocalTarget(ce);
    if (!vd) return false;
    long long size = 0;
    if (!tryEvalInt(ce->getArg(2), size)) return false;
    const LocalInfo& li = locals.find(localKey(vd))->second;
    IntInfo vi;
    intInfo(vd->getType(), vi);
    std::vector<std::string> sp;
    Val sv = emitExpr(ce->getArg(1), sp);
    QualType u8ptr = Ctx->getPointerType(Ctx->UnsignedCharTy);
    std::string src = convertTo(sv, u8ptr, sp, ce->getArg(1)->getExprLoc());
    for (const auto& p : sp) pre.push_back(p);
    std::string srcd = li.addressTaken ? (li.zname + "[0]") : li.zname;
    if (Ctx->getTargetInfo().isLittleEndian() && !vi.isBool) {
        // On a little-endian target a memcpy of exactly sizeof(T) bytes into an
        // integer local has the same value as an unaligned raw *T load. All
        // current native targets (x86-64/AArch64) support unaligned scalar
        // loads, and raw pointer loads are an explicit unsafe operation inside
        // the module's unsafe authorization.
        std::string zt = zincarIntType(vd->getType());
        if (!zt.empty()) {
            std::string lp = freshTemp("loadp");
            pre.push_back("let " + lp + ": *" + zt + " = " + src + ";");
            pre.push_back(srcd + " = " + lp + "[0];");
            return true;
        }
    }
    std::string p = freshTemp("srcp");
    pre.push_back("let " + p + ": *u8 = " + src + ";");
    std::string lhs = srcd;
    std::vector<int> order;
    if (Ctx->getTargetInfo().isLittleEndian()) {
        for (int i = 0; i < static_cast<int>(size); ++i) order.push_back(i);
    } else {
        for (int i = static_cast<int>(size) - 1; i >= 0; --i) order.push_back(i);
    }
    std::string bytes;
    for (int k = 0; k < static_cast<int>(order.size()); ++k) {
        int idx = order[k];
        std::string term = idx == 0 ? (p + "[0]") : ("(" + p + "[" + std::to_string(idx) + "] << " + std::to_string(idx * 8) + ")");
        if (k == 0) bytes = term;
        else bytes = "(" + bytes + " | " + term + ")";
    }
    pre.push_back(lhs + " = " + bytes + ";");
    return true;
}

Val Translator::emitExpr(const Expr* e, std::vector<std::string>& pre, bool discard) {
    if (!e) return Val{"0", QualType(), true};
    // Discarded lvalues need not have a Clang lvalue-to-rvalue cast.
    if (e->isLValue() && e->getType().isVolatileQualified()) {
        error(e->getExprLoc(), "access through a volatile lvalue is not supported");
        return Val{"0", e->getType()};
    }
    if (auto* pe = dyn_cast<ParenExpr>(e)) return emitExpr(pe->getSubExpr(), pre);
    if (auto* ce = dyn_cast<ConstantExpr>(e)) return emitExpr(ce->getSubExpr(), pre);
    if (auto* ew = dyn_cast<ExprWithCleanups>(e)) return emitExpr(ew->getSubExpr(), pre);
    if (auto* fu = dyn_cast<FullExpr>(e)) return emitExpr(fu->getSubExpr(), pre);

    if (auto* il = dyn_cast<IntegerLiteral>(e)) {
        std::string code = emitIntLiteral(il);
        IntInfo ii;
        long long lit = 0;
        if (intInfo(il->getType(), ii) && ii.bits == 64 && ii.isUnsigned &&
            !emittedLiteral(code, lit)) {
            // Values above i64::MAX are spelled as a negative two's-complement
            // expression; mark the slot as unsigned u64 explicitly.
            code = truncateConversion(code, "u64");
        }
        return Val{code, il->getType()};
    }
    if (auto* cl = dyn_cast<CharacterLiteral>(e)) {
        return Val{emitBitPattern(cl->getValue()), cl->getType()};
    }
    if (isa<FloatingLiteral>(e)) {
        error(e->getExprLoc(), "floating-point values are not supported by Zincar v0");
        return Val{"0", e->getType()};
    }
    if (auto* sl = dyn_cast<StringLiteral>(e)) {
        // Direct string expressions occur as decayed arrays in well-formed C;
        // provide a pointer value for convenience.
        QualType pt = Ctx->getPointerType(Ctx->getConstType(Ctx->CharTy));
        return Val{"ptr(" + emitStringLiteral(sl) + ")", pt};
    }
    if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
        if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
            auto it = locals.find(localKey(vd));
            if (it != locals.end()) {
                const LocalInfo& info = it->second;
                if (info.isStruct) {
                    error(dr->getExprLoc(), "using a struct value directly is not supported in v0.1");
                    return Val{"0", vd->getType()};
                }
                if (info.isArray) {
                    error(dr->getExprLoc(), "array used as a value without array-to-pointer decay");
                    return Val{"0", vd->getType()};
                }
                if (info.addressTaken) return Val{info.zname + "[0]", vd->getType()};
                return Val{info.zname, vd->getType()};
            }
            if (vd->getDeclContext()->isTranslationUnit()) {
                auto git = globalNames.find(vd);
                if (git != globalNames.end()) return Val{"self::" + git->second, vd->getType()};
                error(dr->getExprLoc(), "external or unknown global variable '" + vd->getNameAsString() + "'");
                return Val{"0", vd->getType()};
            }
            error(dr->getExprLoc(), "unknown local variable '" + vd->getNameAsString() + "'");
            return Val{"0", vd->getType()};
        }
        if (auto* ec = dyn_cast<EnumConstantDecl>(dr->getDecl())) {
            auto it = enumConstNames.find(ec);
            if (it == enumConstNames.end()) {
                error(dr->getExprLoc(), "enum constant was not registered");
                return Val{"0", ec->getType()};
            }
            return Val{"self::" + it->second, ec->getType()};
        }
        if (auto* fd = dyn_cast<FunctionDecl>(dr->getDecl())) {
            error(dr->getExprLoc(), "function value '" + fd->getNameAsString() + "' used without a direct call (function pointers unsupported)");
            return Val{"0", dr->getType()};
        }
        error(dr->getExprLoc(), "unsupported declaration reference");
        return Val{"0", e->getType()};
    }
    if (auto* uo = dyn_cast<UnaryOperator>(e)) {
        if (uo->getOpcode() == UO_AddrOf) {
            std::string addr = emitLValueAddress(uo->getSubExpr(), pre);
            return Val{addr, uo->getType()};
        }
        if (uo->getOpcode() == UO_Deref) {
            Val lv = emitLValue(uo, pre, false);
            if (isRecordType(lv.qt)) {
                error(uo->getExprLoc(), "using a struct value directly is not supported in v0.1");
                return Val{"0", uo->getType()};
            }
            return Val{lv.code, uo->getType()};
        }
        if (uo->isIncrementDecrementOp()) {
            std::string code = emitIncDec(uo, pre, false);
            return Val{code, uo->getType()};
        }
        return Val{emitUnary(uo, pre), uo->getType()};
    }
    if (auto* ce = dyn_cast<CallExpr>(e)) {
        std::string code = emitCall(ce, pre);
        bool noCode = code.empty();
        return Val{code, ce->getType(), noCode};
    }
    if (auto* bo = dyn_cast<BinaryOperator>(e)) {
        // Assignment operators
        if (bo->isAssignmentOp()) {
            if (bo->getOpcode() == BO_Assign) {
                const Expr* lhs = bo->getLHS();
                const Expr* rhs = bo->getRHS();
                bool rhsSide = hasSideEffects(rhs);
                std::vector<std::string> lp;
                Val lv = emitLValue(lhs, lp, rhsSide);
                std::vector<std::string> rp;
                Val rv = emitExpr(rhs, rp);
                std::string conv = convertTo(rv, lhs->getType(), rp, rhs->getExprLoc());
                for (const auto& p : lp) pre.push_back(p);
                for (const auto& p : rp) pre.push_back(p);
                std::string tmp = freshTemp("set");
                std::string zt = zincarType(lhs->getType());
                if (zt.empty()) zt = "i64";
                pre.push_back("let " + tmp + ": " + zt + " = " + conv + ";");
                pre.push_back(lv.code + " = " + tmp + ";");
                return Val{tmp, lhs->getType()};
            }
            // Compound assignment
            auto* ca = cast<CompoundAssignOperator>(bo);
            const Expr* lhs = ca->getLHS();
            const Expr* rhs = ca->getRHS();
            bool rhsSide = hasSideEffects(rhs);
            std::vector<std::string> lp;
            Val lv = emitLValue(lhs, lp, rhsSide);
            QualType lhsQT = lhs->getType();
            QualType compLhsQT = ca->getComputationLHSType();
            QualType compResQT = ca->getComputationResultType();
            for (const auto& p : lp) pre.push_back(p);
            // Read old value once.
            std::string old = lv.code;
            std::vector<std::string> rp;
            Val rv = emitExpr(rhs, rp);
            // Pointer compound assignment: p += n / p -= n
            if (isPointerType(lhsQT) && (ca->getOpcode() == BO_AddAssign || ca->getOpcode() == BO_SubAssign)) {
                Val lvp{old, lhsQT};
                std::string newp = emitPointerAdd(lvp, rv, ca->getOpcode() == BO_SubAssign, rp, ca->getExprLoc());
                for (const auto& p : rp) pre.push_back(p);
                if (discard && isSimpleIdent(lv.code)) {
                    pre.push_back(lv.code + " = " + stripWholeParens(newp) + ";");
                    return Val{"", lhsQT, true};
                }
                std::string tmp = freshTemp("set");
                std::string zt = zincarType(lhsQT);
                pre.push_back("let " + tmp + ": " + zt + " = " + newp + ";");
                pre.push_back(lv.code + " = " + tmp + ";");
                return Val{tmp, lhsQT};
            }
            // Annotate normalized updates only when C computes and
            // stores signed 64-bit values, and the discarded result needs no
            // temporary. Leave pointers, promotions, effects and value contexts
            // on the explicit expression lowering path.
            const auto* ref = dyn_cast<DeclRefExpr>(lhs->IgnoreParens());
            const auto* var = ref ? dyn_cast<VarDecl>(ref->getDecl()) : nullptr;
            auto signed64 = [&](QualType qt) {
                IntInfo info;
                return intInfo(qt, info) && !info.isUnsigned && info.bits == 64;
            };
            if (discard && !rhsSide && rp.empty() && var && var->hasLocalStorage() &&
                isSimpleIdent(lv.code) && signed64(lhsQT) && signed64(compLhsQT) &&
                signed64(compResQT)) {
                using Op = SourceWriter::CompoundOp;
                std::optional<Op> format;
                switch (ca->getOpcode()) {
                    case BO_AddAssign: format = Op::Add; break;
                    case BO_SubAssign: format = Op::Subtract; break;
                    case BO_MulAssign: format = Op::Multiply; break;
                    case BO_DivAssign: format = Op::Divide; break;
                    default: break;
                }
                if (format) {
                    std::string value = convertTo(rv, compResQT, rp, rhs->getExprLoc());
                    IntInfo rvInfo;
                    QualType srcQT = rhs->IgnoreParenImpCasts()->getType();
                    bool typed64 = intInfo(srcQT, rvInfo) && !rvInfo.isBool &&
                                   rvInfo.bits == 64 && !rvInfo.isUnsigned;
                    const std::string suffix = ".trunc_i64()";
                    bool already = value.size() >= suffix.size() &&
                        value.compare(value.size() - suffix.size(), suffix.size(), suffix) == 0;
                    if (!typed64 && !numericCode(value) && !already)
                        value = truncateConversion(value, "i64");
                    for (const auto& step : rp) pre.push_back(step);
                    pre.push_back(SourceWriter::normalizedUpdate({lv.code, value}, *format, opt.sourceHandoff) + ";");
                    return Val{"", lhsQT};
                }
            }
            // Convert old value to computation LHS type.
            Val oldVal{old, compLhsQT};
            std::string oldConv = convertTo(Val{old, lhsQT}, compLhsQT, rp, lhs->getExprLoc());
            // Build a synthetic operation using a helper lambda mirroring BinaryOperator.
            std::string rhsConv = convertTo(rv, compLhsQT, rp, rhs->getExprLoc());
            // Determine arithmetic op.
            BinaryOperatorKind op = BO_Add;
            switch (ca->getOpcode()) {
                case BO_AddAssign: op = BO_Add; break;
                case BO_SubAssign: op = BO_Sub; break;
                case BO_MulAssign: op = BO_Mul; break;
                case BO_DivAssign: op = BO_Div; break;
                case BO_RemAssign: op = BO_Rem; break;
                case BO_AndAssign: op = BO_And; break;
                case BO_OrAssign:  op = BO_Or; break;
                case BO_XorAssign: op = BO_Xor; break;
                case BO_ShlAssign: op = BO_Shl; break;
                case BO_ShrAssign: op = BO_Shr; break;
                default: error(ca->getExprLoc(), "unsupported compound assignment operator"); return Val{"0", lhsQT};
            }
            IntInfo ci;
            if (!intInfo(compResQT, ci)) {
                error(ca->getExprLoc(), "unsupported compound assignment result type");
                return Val{"0", lhsQT};
            }
            Val lvComp{oldConv, compLhsQT};
            Val rvComp{rhsConv, compLhsQT};
            std::string computed;
            if (op == BO_Shl || op == BO_Shr) {
                // Emulate emitShift using result type through a temporary BinaryOperator-like context.
                std::string l = lvComp.code, r = rvComp.code;
                if (op == BO_Shl) {
                    computed = "(" + l + " << " + r + ")";
                    if (ci.bits < 64) computed = truncateConversion(computed, zincarIntType(compResQT));
                } else {
                    if (ci.bits == 64 && ci.isUnsigned) {
                        long long sh = 0;
                        if (tryEvalInt(ca->getRHS(), sh) && sh >= 0 && sh < 64) {
                            if (sh == 0) computed = l;
                            else {
                                unsigned long long mask = (1ULL << (64 - sh)) - 1ULL;
                                computed = "((" + l + " >> " + std::to_string(sh) + ") & " + std::to_string(mask) + ")";
                            }
                        } else {
                            computed = "ushr64(" + l + ", " + r + ")";
                        }
                    } else {
                        computed = "(" + l + " >> " + r + ")";
                        if (ci.bits < 64) computed = truncateConversion(computed, zincarIntType(compResQT));
                    }
                }
            } else {
                std::string expr;
                const char* ops = nullptr;
                switch (op) {
                    case BO_Add: ops = " + "; break;
                    case BO_Sub: ops = " - "; break;
                    case BO_Mul: ops = " * "; break;
                    case BO_And: ops = " & "; break;
                    case BO_Or:  ops = " | "; break;
                    case BO_Xor: ops = " ^ "; break;
                    default: break;
                }
                if (op == BO_Div || op == BO_Rem) {
                    if (ci.bits == 64 && ci.isUnsigned) {
                        computed = std::string(op == BO_Div ? "udiv64(" : "urem64(") +
                                   lvComp.code + ", " + rvComp.code + ")";
                    } else {
                        expr = "(" + lvComp.code + (op == BO_Div ? " / " : " % ") + rvComp.code + ")";
                        if (ci.bits < 64) computed = truncateConversion(expr, zincarIntType(compResQT));
                        else computed = expr;
                    }
                } else {
                    std::string zt2 = (ci.bits < 64 && ci.bits > 0)
                        ? zincarIntType(compResQT) : std::string();
                    std::string cl = lvComp.code;
                    std::string cr = rvComp.code;
                    if (!zt2.empty()) {
                        cl = stripWholeTrunc(cl, zt2);
                        cr = stripWholeTrunc(cr, zt2);
                    }
                    expr = "(" + cl + ops + cr + ")";
                    if (ci.bits < 64) computed = truncateConversion(expr, zincarIntType(compResQT));
                    else computed = expr;
                }
            }
            // Convert result to LHS type and store.
            std::string stored = convertTo(Val{computed, compResQT}, lhsQT, rp, ca->getExprLoc());
            for (const auto& p : rp) pre.push_back(p);
            // For a discarded update of an ordinary local, there is no
            // result to capture: write the target directly.
            if (discard && isSimpleIdent(lv.code)) {
                pre.push_back(lv.code + " = " + stripWholeParens(stored) + ";");
                return Val{"", lhsQT, true};
            }
            std::string tmp = freshTemp("set");
            std::string zt = zincarType(lhsQT);
            if (zt.empty()) zt = "i64";
            pre.push_back("let " + tmp + ": " + zt + " = " + stored + ";");
            pre.push_back(lv.code + " = " + tmp + ";");
            return Val{tmp, lhsQT};
        }
        // Logical operators need short-circuit preservation.
        if (bo->getOpcode() == BO_LAnd || bo->getOpcode() == BO_LOr) {
            bool isAnd = bo->getOpcode() == BO_LAnd;
            std::vector<std::string> lpre, rpre;
            Val lv = emitExpr(bo->getLHS(), lpre);
            Val rv = emitExpr(bo->getRHS(), rpre);
            if (rpre.empty()) {
                for (const auto& p : lpre) pre.push_back(p);
                std::string l = "(" + lv.code + " != 0)";
                std::string r = "(" + rv.code + " != 0)";
                return Val{"(" + l + (isAnd ? " && " : " || ") + r + ")", bo->getType()};
            }
            // Control-flow lowering for side-effecting right operand.
            for (const auto& p : lpre) pre.push_back(p);
            std::string tmp = freshTemp("logic");
            pre.push_back("var " + tmp + ": i32 = " + std::string(isAnd ? "0" : "1") + ";");
            std::ostringstream block;
            block << "if (" << (isAnd ? "(" + lv.code + " != 0)" : "(" + lv.code + " == 0)") << ") {\n";
            for (const auto& p : rpre) block << "    " << p << "\n";
            block << "    if (" << (isAnd ? "" : "!(") << rv.code << " != 0" << (isAnd ? "" : ")") << ") { " << tmp << " = " << (isAnd ? 1 : 0) << "; }\n";
            block << "}";
            pre.push_back(block.str());
            return Val{tmp, bo->getType()};
        }
        // Comma operator
        if (bo->getOpcode() == BO_Comma) {
            std::ostringstream tmp;
            emitExprStatement(bo->getLHS(), 0, tmp);
            std::string t = tmp.str();
            if (!t.empty() && t.back() == '\n') t.pop_back();
            if (!t.empty()) pre.push_back(t);
            return emitExpr(bo->getRHS(), pre);
        }
        // Pointer arithmetic
        if (bo->getOpcode() == BO_Add || bo->getOpcode() == BO_Sub) {
            QualType lt = bo->getLHS()->getType();
            QualType rt = bo->getRHS()->getType();
            if (isPointerType(lt) || isPointerType(rt)) {
                std::vector<std::string> lpre, rpre;
                Val lv = emitExpr(bo->getLHS(), lpre);
                Val rv = emitExpr(bo->getRHS(), rpre);
                for (const auto& p : lpre) pre.push_back(p);
                for (const auto& p : rpre) pre.push_back(p);
                if (isPointerType(lv.qt) && isPointerType(rv.qt)) {
                    if (bo->getOpcode() == BO_Sub) {
                        return Val{emitPointerDiff(lv, rv, pre, bo->getExprLoc()), bo->getType()};
                    }
                    error(bo->getExprLoc(), "addition of two pointers is not valid C");
                    return Val{"0", bo->getType()};
                }
                Val pv = isPointerType(lv.qt) ? lv : rv;
                Val iv = isPointerType(lv.qt) ? rv : lv;
                return Val{emitPointerAdd(pv, iv, bo->getOpcode() == BO_Sub, pre, bo->getExprLoc()), bo->getType()};
            }
        }
        // Comparisons
        if (bo->isComparisonOp()) {
            std::vector<std::string> lpre, rpre;
            Val lv = emitExpr(bo->getLHS(), lpre);
            Val rv = emitExpr(bo->getRHS(), rpre);
            if (!rpre.empty()) {
                if (!isLiteralCode(lv.code)) {
                    std::string zt = zincarType(lv.qt);
                    if (!zt.empty()) {
                        std::string tmp = freshTemp("cmp");
                        lpre.push_back("let " + tmp + ": " + zt + " = " + lv.code + ";");
                        lv.code = tmp;
                    }
                }
            }
            for (const auto& p : lpre) pre.push_back(p);
            for (const auto& p : rpre) pre.push_back(p);
            return Val{emitComparison(bo, lv, rv, pre), bo->getType()};
        }
        // Shifts
        if (bo->getOpcode() == BO_Shl || bo->getOpcode() == BO_Shr) {
            std::vector<std::string> lpre, rpre;
            Val lv = emitExpr(bo->getLHS(), lpre);
            Val rv = emitExpr(bo->getRHS(), rpre);
            for (const auto& p : lpre) pre.push_back(p);
            for (const auto& p : rpre) pre.push_back(p);
            return Val{emitShift(bo, lv, rv, pre), bo->getType()};
        }
        // Plain arithmetic / bitwise
        {
            std::vector<std::string> lpre, rpre;
            Val lv = emitExpr(bo->getLHS(), lpre);
            Val rv = emitExpr(bo->getRHS(), rpre);
            if (!rpre.empty() && !isLiteralCode(lv.code)) {
                std::string zt = zincarType(lv.qt);
                if (!zt.empty()) {
                    std::string tmp = freshTemp("op");
                    lpre.push_back("let " + tmp + ": " + zt + " = " + lv.code + ";");
                    lv.code = tmp;
                }
            }
            for (const auto& p : lpre) pre.push_back(p);
            for (const auto& p : rpre) pre.push_back(p);
            return Val{emitIntegerBinop(bo, lv, rv, pre), bo->getType()};
        }
    }
    if (auto* co = dyn_cast<ConditionalOperator>(e)) {
        QualType crt = co->getType();
        long long ccv = 0;
        if (tryEvalInt(co->getCond(), ccv) && !hasSideEffects(co->getCond())) {
            const Expr* chosen = ccv != 0 ? co->getTrueExpr() : co->getFalseExpr();
            if (crt->isVoidType()) {
                std::vector<std::string> cp;
                Val cvv = emitExpr(chosen, cp);
                for (const auto& p : cp) pre.push_back(p);
                if (!cvv.noCode && !cvv.code.empty()) pre.push_back(cvv.code + ";");
                return Val{"", crt, true};
            }
            std::vector<std::string> cp;
            Val cvv = emitExpr(chosen, cp);
            std::string conv = convertTo(cvv, crt, cp, chosen->getExprLoc());
            for (const auto& p : cp) pre.push_back(p);
            return Val{conv, crt};
        }
        std::vector<std::string> cpre;
        std::string cond = emitCondition(co->getCond(), cpre);
        for (const auto& p : cpre) pre.push_back(p);
        QualType rt = co->getType();
        if (rt->isVoidType()) {
            std::vector<std::string> tp, fp;
            Val tv = emitExpr(co->getTrueExpr(), tp);
            Val fv = emitExpr(co->getFalseExpr(), fp);
            (void)tv; (void)fv;
            std::ostringstream b;
            b << "if (" << cond << ") {\n";
            for (const auto& p : tp) b << "    " << p << "\n";
            if (!tv.noCode && !tv.code.empty()) b << "    " << tv.code << ";\n";
            b << "} else {\n";
            for (const auto& p : fp) b << "    " << p << "\n";
            if (!fv.noCode && !fv.code.empty()) b << "    " << fv.code << ";\n";
            b << "}";
            pre.push_back(b.str());
            return Val{"", rt, true};
        }
        std::string zt = zincarType(rt);
        if (zt.empty()) { error(co->getExprLoc(), "unsupported conditional result type"); return Val{"0", rt}; }
        std::string tmp = freshTemp("cond");
        std::string zero = (rt->isPointerType() || isIntegerOrBool(rt)) ? "0" : "0";
        pre.push_back("var " + tmp + ": " + zt + " = " + zero + ";");
        std::vector<std::string> tp, fp;
        Val tv = emitExpr(co->getTrueExpr(), tp);
        std::string tc = convertTo(tv, rt, tp, co->getTrueExpr()->getExprLoc());
        Val fv = emitExpr(co->getFalseExpr(), fp);
        std::string fc = convertTo(fv, rt, fp, co->getFalseExpr()->getExprLoc());
        std::ostringstream b;
        b << "if (" << cond << ") {\n";
        for (const auto& p : tp) b << "    " << p << "\n";
        b << "    " << tmp << " = " << tc << ";\n} else {\n";
        for (const auto& p : fp) b << "    " << p << "\n";
        b << "    " << tmp << " = " << fc << ";\n}";
        pre.push_back(b.str());
        return Val{tmp, rt};
    }
    if (auto* ma = dyn_cast<MemberExpr>(e)) {
        Val lv = emitLValue(ma, pre, false);
        if (isRecordType(lv.qt)) {
            error(ma->getExprLoc(), "using a struct value directly is not supported in v0.1");
            return Val{"0", ma->getType()};
        }
        return Val{lv.code, ma->getType()};
    }
    if (auto* ase = dyn_cast<ArraySubscriptExpr>(e)) {
        Val lv = emitLValue(ase, pre, false);
        if (isRecordType(lv.qt)) {
            error(ase->getExprLoc(), "using a struct value directly is not supported in v0.1");
            return Val{"0", ase->getType()};
        }
        return Val{lv.code, ase->getType()};
    }
    if (auto* uett = dyn_cast<UnaryExprOrTypeTraitExpr>(e)) {
        if (uett->getKind() == UETT_SizeOf || uett->getKind() == UETT_PreferredAlignOf ||
            uett->getKind() == UETT_AlignOf) {
            long long cv = 0;
            if (!tryEvalInt(e, cv)) {
                // Evaluate alignment through ASTContext for a type argument.
                QualType qt = uett->getArgumentType();
                if (!qt.isNull()) {
                    if (uett->getKind() == UETT_SizeOf) {
                        if (!qt->isConstantSizeType()) { error(e->getExprLoc(), "sizeof of non-constant size type is not supported"); return Val{"0", e->getType()}; }
                        cv = Ctx->getTypeSizeInChars(qt).getQuantity();
                    } else {
                        cv = Ctx->getTypeAlignInChars(qt).getQuantity();
                    }
                } else {
                    error(e->getExprLoc(), "unsupported sizeof/alignof expression");
                    return Val{"0", e->getType()};
                }
            }
            return Val{emitBitPattern(static_cast<uint64_t>(cv)), e->getType()};
        }
        error(e->getExprLoc(), "unsupported unary expression trait");
        return Val{"0", e->getType()};
    }
    if (auto* ive = dyn_cast<ImplicitValueInitExpr>(e)) {
        QualType qt = ive->getType();
        if (qt->isPointerType()) return Val{"0", qt};
        IntInfo ii;
        if (intInfo(qt, ii)) return Val{ii.isBool ? "false" : "0", qt};
        error(e->getExprLoc(), "zero-initialization of aggregate values is not supported");
        return Val{"0", qt};
    }
    if (auto* cast = dyn_cast<CastExpr>(e)) {
        CastKind kind = cast->getCastKind();
        QualType to = cast->getType();
        if (kind == CK_ToVoid) {
            if (hasSideEffects(cast->getSubExpr())) {
                std::ostringstream tmp;
                emitExprStatement(cast->getSubExpr(), 0, tmp);
                std::string t = tmp.str();
                if (!t.empty() && t.back() == '\n') t.pop_back();
                if (!t.empty()) pre.push_back(t);
            }
            return Val{"", to, true};
        }
        if (kind == CK_LValueToRValue) {
            // An immediately read integer compound literal has no observable
            // object identity. Emit its converted initializer at the read,
            // not a synthetic object. Writes and address-taking still pass
            // through the lvalue paths and remain unsupported.
            if (const auto* literal = dyn_cast<CompoundLiteralExpr>(
                    cast->getSubExpr()->IgnoreParenImpCasts())) {
                if (isIntegerOrBool(to) && !literal->getType().isVolatileQualified()) {
                    const Expr* initializer = literal->getInitializer();
                    if (const auto* list = dyn_cast<InitListExpr>(initializer)) {
                        initializer = list->getNumInits() == 1 ? list->getInit(0) : nullptr;
                    }
                    if (initializer) {
                        Val value = emitExpr(initializer, pre);
                        return Val{convertTo(value, to, pre, literal->getExprLoc()), to};
                    }
                }
            }
            Val lv = emitLValue(cast->getSubExpr(), pre, false);
            if (isRecordType(lv.qt) || isArrayType(lv.qt)) {
                error(cast->getExprLoc(), "aggregate values are not supported in value position");
                return Val{"0", to};
            }
            return Val{lv.code, to};
        }
        if (kind == CK_ArrayToPointerDecay) {
            const Expr* inner = cast->getSubExpr()->IgnoreParenImpCasts();
            if (auto* sl = dyn_cast<StringLiteral>(inner)) {
                return Val{"ptr(" + emitStringLiteral(sl) + ")", to};
            }
            if (auto* dr = dyn_cast<DeclRefExpr>(inner)) {
                if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
                    auto it = locals.find(localKey(vd));
                    if (it != locals.end() && it->second.isArray) {
                        return Val{"ptr(" + it->second.zname + ")", to};
                    }
                    if (vd->getDeclContext()->isTranslationUnit()) {
                        error(cast->getExprLoc(), "global array decay is not supported");
                        return Val{"0", to};
                    }
                }
            }
            error(cast->getExprLoc(), "unsupported array-to-pointer decay expression");
            return Val{"0", to};
        }
        if (kind == CK_FunctionToPointerDecay || kind == CK_BuiltinFnToFnPtr) {
            error(cast->getExprLoc(), "function pointers are not supported");
            return Val{"0", to};
        }
        if (kind == CK_NullToPointer) {
            return Val{"0", to};
        }
        if (kind == CK_IntegralToFloating || kind == CK_FloatingToIntegral || kind == CK_FloatingCast) {
            error(cast->getExprLoc(), "floating-point conversions are not supported by Zincar v0");
            return Val{"0", to};
        }
        if (kind == CK_BitCast || kind == CK_AddressSpaceConversion ||
            kind == CK_IntegralCast || kind == CK_IntegralToPointer || kind == CK_PointerToIntegral ||
            kind == CK_IntegralToBoolean || kind == CK_BooleanToSignedIntegral ||
            kind == CK_PointerToBoolean || kind == CK_NoOp || kind == CK_LValueBitCast) {
            std::vector<std::string> subPre;
            Val inner = emitExpr(cast->getSubExpr(), subPre);
            for (const auto& p : subPre) pre.push_back(p);
            std::string code = convertTo(inner, to, pre, cast->getExprLoc());
            return Val{code, to};
        }
        if (kind == CK_UncheckedDerivedToBase || kind == CK_DerivedToBase) {
            error(cast->getExprLoc(), "C++ casts are not supported");
            return Val{"0", to};
        }
        error(cast->getExprLoc(), std::string("unsupported cast kind: ") + cast->getCastKindName());
        return Val{"0", to};
    }
    if (auto* il = dyn_cast<InitListExpr>(e)) {
        error(il->getExprLoc(), "compound literal / initializer list in expression position is not supported");
        return Val{"0", il->getType()};
    }
    error(e->getExprLoc(), std::string("unsupported expression: ") + e->getStmtClassName());
    return Val{"0", e->getType()};
}

// bool helper kept local to conditional handling.
bool Translator::isIntegerOrBool(QualType qt) const {
    IntInfo ii;
    return intInfo(qt, ii);
}

static std::string formatGeneratedSource(const std::string& src) {
    std::ostringstream out;
    size_t start = 0;
    int depth = 0;
    while (start <= src.size()) {
        size_t nl = src.find('\n', start);
        bool last = (nl == std::string::npos);
        std::string line = src.substr(start, last ? std::string::npos : nl - start);
        start = last ? src.size() + 1 : nl + 1;
        if (!line.empty() && line.back() == '\r') line.pop_back();
        size_t a = 0, b = line.size();
        while (a < b && (line[a] == ' ' || line[a] == '\t')) ++a;
        while (b > a && (line[b - 1] == ' ' || line[b - 1] == '\t')) --b;
        std::string t = line.substr(a, b - a);
        if (t.empty()) { out << "\n"; continue; }
        bool comment = t.rfind("//", 0) == 0;
        int opens = 0, closes = 0;
        if (!comment) {
            bool inStr = false, inChr = false;
            for (size_t i = 0; i < t.size(); ++i) {
                char c = t[i];
                if (inStr || inChr) {
                    if (c == '\\') { if (i + 1 < t.size()) ++i; continue; }
                    if (inStr && c == '"') inStr = false;
                    if (inChr && c == '\'') inChr = false;
                    continue;
                }
                if (c == '/' && i + 1 < t.size() && t[i + 1] == '/') break;
                if (c == '"') { inStr = true; continue; }
                if (c == '\'') { inChr = true; continue; }
                if (c == '{') ++opens;
                else if (c == '}') ++closes;
            }
        }
        int leadingClose = 0;
        if (!comment) while (leadingClose < static_cast<int>(t.size()) && t[leadingClose] == '}') ++leadingClose;
        int ind = depth - leadingClose;
        if (ind < 0) ind = 0;
        out << std::string(static_cast<size_t>(ind) * 4, ' ') << t << "\n";
        depth += opens - closes;
        if (depth < 0) depth = 0;
        if (last) break;
    }
    return out.str();
}

bool Translator::run(ASTContext& ctx, TranslationUnitDecl* tu) {
    Ctx = &ctx;
    SM = &ctx.getSourceManager();
    if (!collectTranslationUnit(tu)) return false;

    std::ostringstream body;
    emitStructsAndConsts(body);
    for (const FunctionDecl* fd : orderedFuncs) {
        if (hadError) break;
        emitFunction(fd, body);
    }
    if (hadError) return false;

    std::ostringstream out;
    out << "// Generated by Zincar Translate " << ZTR_VERSION << " (deterministic C to Zincar source).\n";
    out << "// Source semantics: target C ABI layout, two's-complement wraparound for\n";
    out << "// defined C operations; signed overflow and other C UB inherit no new guarantee.\n";
    out << "// Persistent manual edits belong in the vendor patches/ directory.\n";
    if (!opt.licenseFile.empty()) {
        std::ifstream lf(opt.licenseFile, std::ios::binary);
        if (!lf) {
            errorNoLoc("cannot read license file: " + opt.licenseFile);
            return false;
        }
        out << "//\n// Upstream license notice (preserved verbatim below):\n";
        std::string line;
        bool first = true;
        while (std::getline(lf, line)) {
            if (!line.empty() && line.back() == '\r') line.pop_back();
            if (first) { out << "// " << line << "\n"; first = false; }
            else out << "// " << line << "\n";
        }
    }
    out << "\nunsafe module " << opt.module << ";\n\n";
    emitPrelude(out);
    std::string bodyStr = body.str();
    out << bodyStr;
    if (!bodyStr.empty() && bodyStr.back() != '\n') out << "\n";
    output_ = formatGeneratedSource(out.str());
    while (output_.size() > 1 && output_.back() == '\n' &&
           output_[output_.size() - 2] == '\n') {
        output_.pop_back();
    }
    return !hadError;
}

} // namespace ztr
