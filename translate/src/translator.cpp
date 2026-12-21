#include "ztr/translator.h"
#include "ztr/source_writer.h"

#include <clang/AST/ASTConsumer.h>
#include <clang/AST/DeclVisitor.h>
#include <clang/AST/RecursiveASTVisitor.h>
#include <clang/AST/RecordLayout.h>
#include <clang/AST/StmtVisitor.h>
#include <clang/Basic/SourceManager.h>
#include <llvm/Support/raw_ostream.h>

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <functional>
#include <sstream>

using namespace clang;

namespace ztr {

namespace {

static const char* kReservedWords[] = {
    "fn", "let", "var", "if", "else", "while", "for", "switch", "case", "default",
    "return", "break", "continue", "const", "true", "false", "sizeof", "unsafe",
    "struct", "enum", "match", "in", "module", "import", "pub", "use", "self",
    "mut", "as", "std",
    // builtin names and type names cannot be ordinary identifiers
    "alloc", "len", "ptr", "get8", "get64", "put8", "put64", "panic",
    "slice_copy", "slice_overlaps", "view_mut", "read_view", "write_view",
    "ushr64", "udiv64", "urem64",
    "sys_read", "sys_write", "sys_open", "sys_close", "sys_exit", "sys_fork",
    "sys_execve", "sys_wait4", "sys_pipe", "sys_dup2", "sys_getpid", "sys_mkdir",
    "sys_unlink", "sys_chmod", "sys_access", "sys_chdir", "sys_stat",
    "sys_getdents", "sys_getcwd", "sys_create", "sys_rename", "sys_mem_alloc",
    "sys_mem_free", "sys_lock_open", "sys_monotonic_ns", "sys_open_append",
    "sys_sleep_ms", "sys_open_dir", "sys_realtime", "sys_set_cloexec",
    "sys_create_exclusive", "sys_local_tcp_open", "sys_local_tcp_step",
    "i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "bool", "str",
    "f32", "f64",
    "f32_from_bits", "f32_to_bits", "f32_from_i64", "i64_from_f32", "f32_from_f64",
    "f64_from_bits", "f64_to_bits", "f64_from_i64", "i64_from_f64", "f64_from_f32",
    nullptr
};

static const char* kHelperNames[] = {
    "rotl32", "rotl64", "bswap32", "bswap64",
    "memcpy", "memset", "memcmp",
    "u64_to_f32", "u64_to_f64", "u64_from_f32", "u64_from_f64",
    nullptr
};

static std::string trimCopy(const std::string& s) {
    size_t a = 0, b = s.size();
    while (a < b && std::isspace(static_cast<unsigned char>(s[a]))) ++a;
    while (b > a && std::isspace(static_cast<unsigned char>(s[b - 1]))) --b;
    return s.substr(a, b - a);
}

// Translator-emitted helpers and temporaries use natural names below and never
// introduce the historical ztr_ prefix. C source identifiers are preserved as
// written, including any source name that starts with ztr_.

class ReachVisitor : public RecursiveASTVisitor<ReachVisitor> {
public:
    explicit ReachVisitor(Translator& t) : T(t) {}
    bool VisitDeclRefExpr(DeclRefExpr* dr) {
        if (auto* fd = dyn_cast<FunctionDecl>(dr->getDecl())) {
            const FunctionDecl* def = T.definitionOf(fd);
            if (def && T.isProjectLoc(def->getLocation())) {
                pending.push_back(def);
            }
        }
        if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
            if (vd->getDeclContext()->isTranslationUnit()) pendingVars.push_back(vd);
        }
        if (auto* ec = dyn_cast<EnumConstantDecl>(dr->getDecl())) pendingEnums.push_back(ec);
        return true;
    }
    Translator& T;
    std::vector<const FunctionDecl*> pending;
    std::vector<const VarDecl*> pendingVars;
    std::vector<const EnumConstantDecl*> pendingEnums;
};

class DepVisitor : public RecursiveASTVisitor<DepVisitor> {
public:
    explicit DepVisitor(Translator& t) : T(t) {}
    bool VisitVarDecl(VarDecl* vd) {
        if (vd->isLocalVarDecl() || isa<ParmVarDecl>(vd)) T.collectTypeDependencies(vd->getType());
        return true;
    }
    bool VisitExpr(Expr* e) {
        T.collectTypeDependencies(e->getType());
        return true;
    }
    bool VisitDeclRefExpr(DeclRefExpr* dr) {
        if (auto* ec = dyn_cast<EnumConstantDecl>(dr->getDecl())) T.noteEnumConst(ec);
        if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
            if (vd->getDeclContext()->isTranslationUnit()) T.addWantedGlobal(vd);
        }
        return true;
    }
    Translator& T;
};

class AddrTakenVisitor : public RecursiveASTVisitor<AddrTakenVisitor> {
public:
    explicit AddrTakenVisitor(std::set<const VarDecl*>& out) : out(out) {}
    bool VisitUnaryOperator(UnaryOperator* uo) {
        if (uo->getOpcode() == UO_AddrOf) {
            const Expr* e = uo->getSubExpr()->IgnoreParenImpCasts();
            if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
                if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) out.insert(vd);
            }
        }
        return true;
    }
    std::set<const VarDecl*>& out;
};

class AddrUseCounter : public RecursiveASTVisitor<AddrUseCounter> {
public:
    explicit AddrUseCounter(Translator& t) : T(t) {}
    bool VisitUnaryOperator(UnaryOperator* uo) {
        if (uo->getOpcode() == UO_AddrOf) {
            const Expr* e = uo->getSubExpr()->IgnoreParenImpCasts();
            if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
                if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
                    const VarDecl* k = T.localKey(vd);
                    total[k]++;
                }
            }
        }
        return true;
    }
    Translator& T;
    std::map<const VarDecl*, int> total;
};

class ModifiedParamVisitor : public RecursiveASTVisitor<ModifiedParamVisitor> {
public:
    explicit ModifiedParamVisitor(std::set<const VarDecl*>& out) : out(out) {}
    bool VisitBinaryOperator(BinaryOperator* bo) {
        if (bo->isAssignmentOp()) {
            const Expr* e = bo->getLHS()->IgnoreParenImpCasts();
            if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
                if (isa<ParmVarDecl>(dr->getDecl())) out.insert(cast<VarDecl>(dr->getDecl()));
            }
        }
        return true;
    }
    bool VisitUnaryOperator(UnaryOperator* uo) {
        if (uo->isIncrementDecrementOp() || uo->getOpcode() == UO_AddrOf) {
            // A small memcpy can elide address materialization while still
            // writing to the parameter's local copy.
            const Expr* e = uo->getSubExpr()->IgnoreParenImpCasts();
            if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
                if (isa<ParmVarDecl>(dr->getDecl())) out.insert(cast<VarDecl>(dr->getDecl()));
            }
        }
        return true;
    }
    std::set<const VarDecl*>& out;
};

class IdentVisitor : public RecursiveASTVisitor<IdentVisitor> {
public:
    explicit IdentVisitor(std::set<std::string>& out) : out(out) {}
    bool VisitNamedDecl(NamedDecl* d) {
        if (!d->getName().empty()) out.insert(d->getName().str());
        return true;
    }
    std::set<std::string>& out;
};

class FloatAuditVisitor : public RecursiveASTVisitor<FloatAuditVisitor> {
public:
    explicit FloatAuditVisitor(Translator& t) : T(t) {}
    bool VisitExpr(Expr* e) {
        if (!e) return true;
        QualType qt = e->getType();
        if (!qt.isNull()) {
            if (qt->isAnyComplexType()) {
                T.error(e->getExprLoc(), "complex floating-point values are not supported by the Zincar translator");
            } else if (T.floatKind(qt) == FloatKind::Unsupported) {
                T.error(e->getExprLoc(), "floating-point type '" + qt.getAsString() +
                          "' is not supported (only C float and double are supported)");
            } else {
                QualType leaf = qt.getCanonicalType();
                bool indirect = false;
                while (leaf->isPointerType() || leaf->isArrayType()) {
                    indirect = true;
                    if (leaf->isPointerType()) leaf = leaf->getAs<PointerType>()->getPointeeType();
                    else leaf = leaf->getAsArrayTypeUnsafe()->getElementType();
                }
                bool addrOf = false;
                if (auto* uo = dyn_cast<UnaryOperator>(e))
                    addrOf = uo->getOpcode() == UO_AddrOf;
                if (indirect && !addrOf && !reportedIndirectFloat &&
                    (leaf->isFloatingType() || leaf->isAnyComplexType())) {
                    if (qt->isArrayType())
                        T.error(e->getExprLoc(), "arrays of floating-point values are not supported by Zincar");
                    else
                        T.error(e->getExprLoc(), "pointers to floating-point types are not supported by Zincar");
                    reportedIndirectFloat = true;
                }
            }
        }
        if (auto* uett = dyn_cast<UnaryExprOrTypeTraitExpr>(e)) {
            QualType at = uett->isArgumentType() ? uett->getArgumentType()
                                                 : uett->getArgumentExpr()->getType();
            if (!at.isNull()) {
                if (at->isAnyComplexType()) {
                    T.error(e->getExprLoc(), "complex floating-point types are not supported by the Zincar translator");
                } else if (T.floatKind(at) == FloatKind::Unsupported) {
                    T.error(e->getExprLoc(), "floating-point type '" + at.getAsString() +
                              "' is not supported (only C float and double are supported)");
                } else {
                    QualType leaf = at.getCanonicalType();
                    bool indirect = false;
                    while (leaf->isPointerType() || leaf->isArrayType()) {
                        indirect = true;
                        if (leaf->isPointerType()) leaf = leaf->getAs<PointerType>()->getPointeeType();
                        else leaf = leaf->getAsArrayTypeUnsafe()->getElementType();
                    }
                    if (indirect && !reportedIndirectFloat &&
                        (leaf->isFloatingType() || leaf->isAnyComplexType())) {
                        T.error(e->getExprLoc(), "pointers or arrays to floating-point types are not supported by Zincar");
                        reportedIndirectFloat = true;
                    }
                }
            }
        }
        T.checkFloatFeatures(e);
        return true;
    }
    Translator& T;
    bool reportedIndirectFloat = false;
};

} // namespace

Translator::Translator(const Options& options) : opt(options) {
    for (const char* w : kReservedWords) if (w) reserved.insert(w);
    for (const char* h : kHelperNames) if (h) reserved.insert(h);
}

Translator::~Translator() = default;

void Translator::error(const SourceLocation& loc, const std::string& msg) {
    hadError = true;
    std::ostringstream os;
    if (loc.isValid() && SM) {
        SourceLocation exp = SM->getExpansionLoc(loc);
        PresumedLoc pl = SM->getPresumedLoc(exp);
        if (pl.isValid()) {
            os << pl.getFilename() << ":" << pl.getLine() << ":" << pl.getColumn() << ": error: " << msg;
        } else {
            os << "<input>: error: " << msg;
        }
    } else {
        os << "<input>: error: " << msg;
    }
    diagnostics_.push_back(os.str());
}

void Translator::errorAtDecl(const Decl* d, const std::string& msg) {
    error(d ? d->getLocation() : SourceLocation(), msg);
}

void Translator::errorNoLoc(const std::string& msg) {
    error(SourceLocation(), msg);
}

std::string Translator::indent(int depth) const {
    return std::string(static_cast<size_t>(depth) * 4, ' ');
}

bool Translator::isProjectLoc(const SourceLocation& loc) const {
    if (!SM || loc.isInvalid()) return false;
    SourceLocation exp = SM->getExpansionLoc(loc);
    if (exp.isInvalid()) return false;
    if (SM->isInSystemHeader(exp)) return false;
    FileID fid = SM->getFileID(exp);
    if (fid.isInvalid()) return false;
    auto fe = SM->getFileEntryRefForID(fid);
    if (!fe) return false;
    llvm::StringRef name = fe->getName();
    if (name.empty() || name[0] == '<') return false;
    if (name.starts_with("/usr/") && !name.contains("zincar")) {
        // System headers are normally marked already; this catches resource
        // headers that were not marked as system by a hand-written argument list.
        return false;
    }
    return true;
}

bool Translator::isProjectDecl(const Decl* d) const {
    return d && d->getLocation().isValid() && isProjectLoc(d->getLocation());
}

const FunctionDecl* Translator::definitionOf(const FunctionDecl* fd) const {
    if (!fd) return nullptr;
    fd = fd->getCanonicalDecl();
    auto it = defs.find(fd);
    if (it != defs.end()) return it->second;
    return nullptr;
}

bool Translator::intInfo(QualType qt, IntInfo& out) const {
    out = IntInfo{};
    if (!Ctx) return false;
    qt = qt.getCanonicalType();
    if (qt->isEnumeralType()) {
        const EnumDecl* ed = qt->getAs<EnumType>()->getDecl();
        if (ed) {
            QualType ut = ed->getIntegerType();
            if (!ut.isNull()) return intInfo(ut, out);
        }
        return false;
    }
    if (qt->isBooleanType()) {
        out.bits = 8; out.isUnsigned = true; out.isBool = true; out.valid = true;
        return true;
    }
    if (!qt->isIntegerType()) return false;
    if (qt->isFloatingType()) return false;
    out.bits = Ctx->getTypeSize(qt);
    if (out.bits != 8 && out.bits != 16 && out.bits != 32 && out.bits != 64) return false;
    out.isUnsigned = qt->isUnsignedIntegerType();
    out.isBool = false;
    out.valid = true;
    return true;
}

bool Translator::isVoidType(QualType qt) const {
    return qt.getCanonicalType()->isVoidType();
}

FloatKind Translator::floatKind(QualType qt) const {
    if (!Ctx || qt.isNull()) return FloatKind::None;
    QualType canon = qt.getCanonicalType();
    if (canon->isAnyComplexType()) return FloatKind::None;
    if (!canon->isFloatingType()) return FloatKind::None;
    QualType unq = canon.getUnqualifiedType();
    const BuiltinType* bt = unq->getAs<BuiltinType>();
    if (!bt) return FloatKind::Unsupported;
    if (bt->getKind() == BuiltinType::Float) return FloatKind::F32;
    if (bt->getKind() == BuiltinType::Double) return FloatKind::F64;
    return FloatKind::Unsupported;
}

bool Translator::isSupportedFloat(QualType qt) const {
    FloatKind fk = floatKind(qt);
    return fk == FloatKind::F32 || fk == FloatKind::F64;
}

std::string Translator::formatFloatBits(QualType qt, uint64_t bits) const {
    FloatKind fk = floatKind(qt);
    char buf[64];
    if (fk == FloatKind::F32) {
        std::snprintf(buf, sizeof(buf), "f32_from_bits(0x%08xu32)",
                      static_cast<unsigned>(bits & 0xffffffffULL));
    } else if (fk == FloatKind::F64) {
        std::snprintf(buf, sizeof(buf), "f64_from_bits(0x%016llxu64)",
                      static_cast<unsigned long long>(bits));
    } else {
        return {};
    }
    return buf;
}

std::string Translator::floatZeroLiteral(QualType qt) const {
    return formatFloatBits(qt, 0);
}

std::string Translator::floatOneLiteral(QualType qt) const {
    if (floatKind(qt) == FloatKind::F32) {
        return formatFloatBits(qt, 0x3f800000ULL);
    }
    if (floatKind(qt) == FloatKind::F64) {
        return formatFloatBits(qt, 0x3ff0000000000000ULL);
    }
    return {};
}

bool Translator::checkFloatFeatures(const Expr* e) {
    if (!e || !Ctx) return true;
    if (floatEnvReported) return true;
    const LangOptions& lo = Ctx->getLangOpts();
    FPOptions baseline(lo);
    FPOptions actual = e->getFPFeaturesInEffect(lo);
    if (actual.getAsOpaqueInt() != baseline.getAsOpaqueInt()) {
        error(e->getExprLoc(),
              "floating-point environment, rounding-mode, contraction or fast-math options are not supported by the Zincar translator");
        floatEnvReported = true;
        return false;
    }
    return true;
}

bool Translator::isPointerType(QualType qt) const {
    return qt.getCanonicalType()->isPointerType();
}

bool Translator::isRecordType(QualType qt) const {
    return qt.getCanonicalType()->isRecordType();
}

bool Translator::isArrayType(QualType qt) const {
    return qt.getCanonicalType()->isArrayType();
}

const RecordDecl* Translator::recordOf(QualType qt) const {
    qt = qt.getCanonicalType();
    if (auto* rt = qt->getAs<RecordType>()) return rt->getDecl();
    return nullptr;
}

QualType Translator::pointeeOf(QualType qt) const {
    qt = qt.getCanonicalType();
    if (auto* pt = qt->getAs<PointerType>()) return pt->getPointeeType();
    return QualType();
}

std::string Translator::zincarIntType(QualType qt) {
    IntInfo info;
    if (!intInfo(qt, info)) return {};
    if (info.isBool) return "bool";
    switch (info.bits) {
        case 8:  return info.isUnsigned ? "u8" : "i8";
        case 16: return info.isUnsigned ? "u16" : "i16";
        case 32: return info.isUnsigned ? "u32" : "i32";
        case 64: return info.isUnsigned ? "u64" : "i64";
        default: return {};
    }
}

std::string Translator::recordName(const RecordDecl* rd) const {
    if (!rd) return {};
    rd = rd->getDefinition() ? rd->getDefinition() : rd;
    auto it = recordNames.find(rd);
    if (it != recordNames.end()) return it->second;
    // also try canonical definition pointer
    auto it2 = recordNames.find(cast<RecordDecl>(rd->getCanonicalDecl()));
    if (it2 != recordNames.end()) return it2->second;
    return {};
}

std::string Translator::fieldName(const FieldDecl* fd) const {
    auto it = fieldNames.find(fd);
    if (it != fieldNames.end()) return it->second;
    return fd->getName().str();
}

std::string Translator::zincarPointerType(QualType pointee) {
    pointee = pointee.getCanonicalType();
    if (pointee->isVoidType()) return "*u8";
    if (pointee->isFloatingType() || pointee->isAnyComplexType()) return {};
    std::string inner = zincarType(pointee);
    if (inner.empty()) return {};
    return "*" + inner;
}

std::string Translator::zincarType(QualType qt) {
    if (!Ctx) return {};
    qt = qt.getCanonicalType();
    if (qt->isVoidType()) return "void";
    if (qt->isBooleanType()) return "bool";
    if (qt->isEnumeralType()) {
        const EnumDecl* ed = qt->getAs<EnumType>()->getDecl();
        QualType ut = ed ? ed->getIntegerType() : QualType();
        if (!ut.isNull()) return zincarType(ut);
    }
    IntInfo info;
    if (intInfo(qt, info)) return zincarIntType(qt);
    if (floatKind(qt) == FloatKind::F32) return "f32";
    if (floatKind(qt) == FloatKind::F64) return "f64";
    if (qt->isFloatingType() || qt->isAnyComplexType()) return {};
    if (auto* pt = qt->getAs<PointerType>()) {
        return zincarPointerType(pt->getPointeeType());
    }
    if (auto* at = qt->getAsArrayTypeUnsafe()) {
        if (auto* cat = dyn_cast<ConstantArrayType>(at)) {
            std::string elem = zincarType(cat->getElementType());
            if (elem.empty()) return {};
            return "[" + std::to_string(cat->getSize().getZExtValue()) + "]" + elem;
        }
        return {};
    }
    if (auto* rt = qt->getAs<RecordType>()) {
        std::string n = recordName(rt->getDecl());
        if (n.empty()) return {};
        return "self::" + n;
    }
    return {};
}

bool Translator::checkValueType(QualType qt, const SourceLocation& loc, const char* what) {
    if (qt->isVoidType()) { error(loc, std::string("void is not a ") + what); return false; }
    if (qt->isAnyComplexType()) { error(loc, std::string("complex ") + what + " is not supported"); return false; }
    FloatKind fk = floatKind(qt);
    if (fk == FloatKind::Unsupported) {
        error(loc, std::string("floating-point type '") + qt.getAsString() +
                   "' is not supported (only C float and double are supported)");
        return false;
    }
    if (fk == FloatKind::F32 || fk == FloatKind::F64) return true;
    if (qt->isFunctionType() || qt->isFunctionPointerType()) {
        error(loc, std::string("function-pointer ") + what + " is not supported"); return false;
    }
    IntInfo info;
    if (intInfo(qt, info)) return true;
    if (qt->isPointerType()) {
        QualType p = pointeeOf(qt);
        if (p.isVolatileQualified()) { error(loc, "pointer to volatile is not supported"); return false; }
        if (p->isFunctionType()) { error(loc, "pointer to function is not supported"); return false; }
        if (p->isFloatingType() || p->isAnyComplexType()) {
            error(loc, "pointers to floating-point types are not supported by Zincar");
            return false;
        }
        if (p->isVoidType()) return true;
        if (p->isRecordType()) {
            const RecordDecl* rd = recordOf(p);
            if (!rd || !rd->getDefinition()) { error(loc, "pointer to incomplete record type is not supported"); return false; }
            return true;
        }
        return checkValueType(p, loc, "pointer element type");
    }
    if (qt->isArrayType()) {
        if (what && std::string(what) == "variable") {
            const ConstantArrayType* cat = dyn_cast<ConstantArrayType>(qt.getCanonicalType());
            if (!cat) { error(loc, "variable-length or incomplete array is not supported"); return false; }
            QualType elem = cat->getElementType();
            if (elem->isFloatingType() || elem->isAnyComplexType()) {
                error(loc, "arrays of floating-point values are not supported by Zincar");
                return false;
            }
            IntInfo ei;
            if (!intInfo(elem, ei)) {
                error(loc, "only fixed local arrays of scalar integers are supported");
                return false;
            }
            return true;
        }
        error(loc, std::string("unsupported ") + what + " type: array");
        return false;
    }
    if (qt->isRecordType()) {
        const RecordDecl* rd = recordOf(qt);
        if (!rd || !rd->getDefinition()) { error(loc, "incomplete record type is not supported"); return false; }
        return true;
    }
    error(loc, std::string("unsupported ") + what + " type: " + qt.getAsString());
    return false;
}

bool Translator::layoutMatches(const RecordDecl* rd) const {
    std::string why;
    return validateStructLayout(rd, why);
}

bool Translator::validateStructLayout(const RecordDecl* rd, std::string& why) const {
    const RecordDecl* def = rd->getDefinition();
    if (!def) { why = "record has no definition"; return false; }
    if (def->isUnion()) { why = "union layout is not supported"; return false; }
    const ASTRecordLayout& layout = Ctx->getASTRecordLayout(def);
    unsigned fieldCount = 0;
    unsigned cur = 0; // bytes in Zincar layout
    for (const FieldDecl* fd : def->fields()) {
        ++fieldCount;
        if (fd->isBitField()) { why = "bitfield field '" + fd->getNameAsString() + "' is not supported"; return false; }
        QualType ft = fd->getType();
        if (ft.isVolatileQualified()) { why = "volatile field '" + fd->getNameAsString() + "' is not supported"; return false; }
        if (ft->isFloatingType() || ft->isAnyComplexType()) {
            why = "floating-point field '" + fd->getNameAsString() + "' is not supported by Zincar";
            return false;
        }
        if (ft->isArrayType()) { why = "array field '" + fd->getNameAsString() + "' is not supported in a Zincar struct"; return false; }
        if (ft->isRecordType()) { why = "by-value struct field '" + fd->getNameAsString() + "' is not supported in v0.1"; return false; }
        IntInfo ii;
        unsigned width = 0;
        unsigned zalign = 0;
        if (intInfo(ft, ii)) {
            width = Ctx->getTypeSize(ft) / 8;
            zalign = std::min<unsigned>(width, 8);
        } else if (ft->isPointerType()) {
            QualType pt = ft->getAs<PointerType>()->getPointeeType();
            while (pt->isPointerType()) pt = pt->getAs<PointerType>()->getPointeeType();
            if (pt->isFunctionType()) {
                why = "function pointer field is not supported"; return false;
            }
            if (pt->isFloatingType() || pt->isAnyComplexType()) {
                why = "pointer to floating-point field '" + fd->getNameAsString() + "' is not supported by Zincar";
                return false;
            }
            width = Ctx->getTypeSize(ft) / 8;
            zalign = 8;
        } else {
            why = "unsupported field type '" + ft.getAsString() + "' for '" + fd->getNameAsString() + "'";
            return false;
        }
        uint64_t zoff = (cur + zalign - 1) / zalign * zalign;
        uint64_t coff = layout.getFieldOffset(fd->getFieldIndex()) / 8;
        if (zoff != coff) {
            why = "field '" + fd->getNameAsString() + "' has C offset " + std::to_string(coff) +
                  " but Zincar offset " + std::to_string(zoff);
            return false;
        }
        cur = static_cast<unsigned>(zoff + width);
    }
    if (fieldCount == 0) { why = "empty struct is not supported"; return false; }
    unsigned zsize = (cur + 7) / 8 * 8;
    uint64_t csize = Ctx->getTypeSize(Ctx->getRecordType(def)) / 8;
    if (zsize != csize) {
        why = "C sizeof is " + std::to_string(csize) + " but Zincar struct size is " + std::to_string(zsize);
        return false;
    }
    return true;
}


void Translator::addWantedGlobal(const VarDecl* vd) {
    if (!vd) return;
    if (!vd->getDeclContext()->isTranslationUnit()) return;
    if (wantedGlobals.insert(vd).second) orderedGlobals.push_back(vd);
}

void Translator::noteEnumConst(const EnumConstantDecl* ec) {
    if (!ec) return;
    auto* ed = dyn_cast<EnumDecl>(ec->getDeclContext());
    if (!ed) return;
    auto& list = usedEnums[ed];
    if (std::find(list.begin(), list.end(), ec) == list.end()) list.push_back(ec);
}

void Translator::collectTypeDependencies(QualType qt) {
    if (qt.isNull()) return;
    qt = qt.getCanonicalType();
    if (auto* pt = qt->getAs<PointerType>()) {
        collectTypeDependencies(pt->getPointeeType());
        return;
    }
    if (auto* at = qt->getAsArrayTypeUnsafe()) {
        collectTypeDependencies(at->getElementType());
        return;
    }
    if (auto* rt = qt->getAs<RecordType>()) {
        const RecordDecl* rd = rt->getDecl();
        const RecordDecl* def = rd ? rd->getDefinition() : nullptr;
        if (!def) return;
        if (!isProjectLoc(def->getLocation())) return;
        if (!wantedRecords.insert(def).second) return;
        for (const FieldDecl* fd : def->fields()) collectTypeDependencies(fd->getType());
        return;
    }
    if (qt->isEnumeralType()) {
        const EnumDecl* ed = qt->getAs<EnumType>()->getDecl();
        if (ed) {
            // Ensure deterministic presence in the used-enum table even if no
            // enumerator is referenced in an expression.
            usedEnums[ed];
        }
    }
}

bool Translator::collectTranslationUnit(TranslationUnitDecl* tu) {
    for (Decl* d : tu->decls()) {
        if (auto* fd = dyn_cast<FunctionDecl>(d)) {
            const FunctionDecl* canon = fd->getCanonicalDecl();
            if (defs.find(canon) == defs.end() && fd->hasBody() && isProjectLoc(fd->getLocation())) {
                defs[canon] = fd;
            }
        }
    }
    findEntriesAndReachability(tu);
    if (hadError) return false;
    collectDependencies();
    if (hadError) return false;
    assignNames();
    return !hadError;
}

void Translator::findEntriesAndReachability(TranslationUnitDecl* tu) {
    std::vector<const FunctionDecl*> work;
    for (const auto& name : opt.entries) {
        bool found = false;
        for (Decl* d : tu->decls()) {
            auto* fd = dyn_cast<FunctionDecl>(d);
            if (!fd || fd->getNameAsString() != name) continue;
            const FunctionDecl* def = definitionOf(fd);
            if (!def) continue;
            if (entrySet.insert(def).second) work.push_back(def);
            found = true;
            break;
        }
        if (!found) errorNoLoc("entry function '" + name + "' has no definition in this translation unit");
    }
    std::set<const FunctionDecl*> seen;
    while (!work.empty()) {
        const FunctionDecl* fd = work.back();
        work.pop_back();
        if (!seen.insert(fd).second) continue;
        reachable.insert(fd);
        if (!fd->getBody()) continue;
        ReachVisitor rv(*this);
        rv.TraverseStmt(fd->getBody());
        for (const FunctionDecl* callee : rv.pending) {
            if (!seen.count(callee)) work.push_back(callee);
        }
        for (const VarDecl* gv : rv.pendingVars) addWantedGlobal(gv);
        for (const EnumConstantDecl* ec : rv.pendingEnums) noteEnumConst(ec);
    }
    orderedFuncs.assign(reachable.begin(), reachable.end());
    auto locKey = [&](const Decl* d) {
        SourceLocation exp = SM->getExpansionLoc(d->getLocation());
        PresumedLoc pl = SM->getPresumedLoc(exp);
        std::string file = pl.isValid() ? pl.getFilename() : "";
        unsigned line = pl.isValid() ? pl.getLine() : 0;
        unsigned col = pl.isValid() ? pl.getColumn() : 0;
        return std::make_tuple(file, line, col);
    };
    std::sort(orderedFuncs.begin(), orderedFuncs.end(), [&](const FunctionDecl* a, const FunctionDecl* b) {
        if (locKey(a) != locKey(b)) return locKey(a) < locKey(b);
        return a->getNameAsString() < b->getNameAsString();
    });
}

void Translator::collectDependencies() {
    for (const FunctionDecl* fd : orderedFuncs) {
        collectTypeDependencies(fd->getReturnType());
        for (const ParmVarDecl* pv : fd->parameters()) collectTypeDependencies(pv->getType());
        if (fd->getBody() != nullptr) {
            FloatAuditVisitor fav(*this);
            fav.TraverseStmt(fd->getBody());
            DepVisitor dv(*this);
            dv.TraverseStmt(fd->getBody());
            // Also visit declarations directly in the body through the visitor;
            // VisitVarDecl only fires when TraverseDecl is called, so scan locals
            // explicitly.
            std::function<void(const Stmt*)> scan = [&](const Stmt* s) {
                if (!s) return;
                if (auto* ds = dyn_cast<DeclStmt>(s)) {
                    for (const Decl* d : ds->decls()) {
                        if (auto* vd = dyn_cast<VarDecl>(d)) {
                            collectTypeDependencies(vd->getType());
                            if (vd->getInit()) {
                                DepVisitor iv(*this);
                                iv.TraverseStmt(const_cast<Expr*>(vd->getInit()));
                            }
                        }
                    }
                }
                for (const Stmt* ch : s->children()) scan(ch);
            };
            scan(fd->getBody());
        }
    }
    for (const RecordDecl* rd : wantedRecords) {
        std::string why;
        if (!validateStructLayout(rd, why)) errorAtDecl(rd, "struct '" + rd->getNameAsString() + "' cannot be mapped: " + why);
    }
    orderedRecords.assign(wantedRecords.begin(), wantedRecords.end());
    auto locKey = [&](const Decl* d) {
        SourceLocation exp = SM->getExpansionLoc(d->getLocation());
        PresumedLoc pl = SM->getPresumedLoc(exp);
        return std::make_tuple(std::string(pl.isValid() ? pl.getFilename() : ""),
                               pl.isValid() ? pl.getLine() : 0,
                               pl.isValid() ? pl.getColumn() : 0);
    };
    std::sort(orderedRecords.begin(), orderedRecords.end(), [&](const RecordDecl* a, const RecordDecl* b) {
        return locKey(a) < locKey(b);
    });
    std::sort(orderedGlobals.begin(), orderedGlobals.end(), [&](const VarDecl* a, const VarDecl* b) {
        return locKey(a) < locKey(b);
    });
}

void Translator::assignNames() {
    struct Cand {
        int kind; // 0 record, 1 enum const, 2 global, 3 function
        const void* ptr;
        std::string orig;
        std::string file;
        unsigned line = 0, col = 0;
    };
    std::vector<Cand> cands;
    auto locOf = [&](const Decl* d, std::string& file, unsigned& line, unsigned& col) {
        PresumedLoc pl = SM->getPresumedLoc(SM->getExpansionLoc(d->getLocation()));
        file = pl.isValid() ? pl.getFilename() : "";
        line = pl.isValid() ? pl.getLine() : 0;
        col = pl.isValid() ? pl.getColumn() : 0;
    };
    for (const RecordDecl* rd : orderedRecords) {
        std::string nm = rd->getName().str();
        if (nm.empty()) {
            for (Decl* d : Ctx->getTranslationUnitDecl()->decls()) {
                if (auto* td = dyn_cast<TypedefNameDecl>(d)) {
                    if (td->getUnderlyingType().getCanonicalType() == Ctx->getRecordType(rd)) {
                        nm = td->getName().str();
                        break;
                    }
                }
            }
        }
        if (nm.empty()) nm = "anon_struct";
        std::string f; unsigned l = 0, c = 0; locOf(rd, f, l, c);
        cands.push_back({0, rd, nm, f, l, c});
    }
    // Deterministic enum order by location.
    std::vector<std::pair<const EnumDecl*, std::vector<const EnumConstantDecl*>>> enums(
        usedEnums.begin(), usedEnums.end());
    std::sort(enums.begin(), enums.end(), [&](const auto& a, const auto& b) {
        std::string fa, fb; unsigned la = 0, ca = 0, lb = 0, cb = 0;
        locOf(a.first, fa, la, ca); locOf(b.first, fb, lb, cb);
        return std::make_tuple(fa, la, ca) < std::make_tuple(fb, lb, cb);
    });
    // Sort enum constants by declaration order.
    for (auto& pr : enums) {
        std::vector<const EnumConstantDecl*> list;
        for (const EnumConstantDecl* ec : pr.first->enumerators()) list.push_back(ec);
        pr.second = list;
        for (const EnumConstantDecl* ec : list) {
            std::string f; unsigned l = 0, c = 0; locOf(ec, f, l, c);
            cands.push_back({1, ec, ec->getName().str(), f, l, c});
        }
    }
    for (const VarDecl* vd : orderedGlobals) {
        std::string f; unsigned l = 0, c = 0; locOf(vd, f, l, c);
        cands.push_back({2, vd, vd->getName().str(), f, l, c});
    }
    for (const FunctionDecl* fd : orderedFuncs) {
        std::string f; unsigned l = 0, c = 0; locOf(fd, f, l, c);
        cands.push_back({3, fd, fd->getName().str(), f, l, c});
    }
    std::sort(cands.begin(), cands.end(), [](const Cand& a, const Cand& b) {
        return std::make_tuple(a.file, a.line, a.col, a.kind, a.orig) <
               std::make_tuple(b.file, b.line, b.col, b.kind, b.orig);
    });
    auto uniqueName = [&](const std::string& orig) -> std::string {
        std::string base = orig.empty() ? "anon" : orig;
        for (char& ch : base) if (!(std::isalnum(static_cast<unsigned char>(ch)) || ch == '_')) ch = '_';
        if (std::isdigit(static_cast<unsigned char>(base[0]))) base = "_" + base;
        auto taken = [&](const std::string& n) {
            return reserved.count(n) || topNames.count(n);
        };
        std::string name = base;
        if (taken(name)) name = base + "_c";
        int k = 2;
        while (taken(name)) name = base + "_c" + std::to_string(k++);
        topNames.insert(name);
        return name;
    };
    for (const Cand& cnd : cands) {
        std::string name = uniqueName(cnd.orig);
        switch (cnd.kind) {
            case 0: recordNames[static_cast<const RecordDecl*>(cnd.ptr)] = name; break;
            case 1: enumConstNames[static_cast<const EnumConstantDecl*>(cnd.ptr)] = name; break;
            case 2: globalNames[static_cast<const VarDecl*>(cnd.ptr)] = name; break;
            case 3: funcNames[static_cast<const FunctionDecl*>(cnd.ptr)] = name; break;
        }
    }
    // Field names are per-record; sanitize keywords/builtins deterministically.
    for (const RecordDecl* rd : orderedRecords) {
        const RecordDecl* def = rd->getDefinition();
        if (!def) continue;
        std::set<std::string> used;
        for (const FieldDecl* fd : def->fields()) {
            std::string base = fd->getName().str();
            if (base.empty()) base = "field";
            auto taken = [&](const std::string& n) { return reserved.count(n) || used.count(n); };
            std::string name = base;
            if (taken(name)) name = base + "_f";
            int k = 2;
            while (taken(name)) name = base + "_f" + std::to_string(k++);
            used.insert(name);
            fieldNames[fd] = name;
        }
    }
}

std::string Translator::sanitizeLocal(const std::string& name) {
    std::string base = name.empty() ? "v" : name;
    for (char& ch : base) if (!(std::isalnum(static_cast<unsigned char>(ch)) || ch == '_')) ch = '_';
    if (std::isdigit(static_cast<unsigned char>(base[0]))) base = "_" + base;
    auto taken = [&](const std::string& n) {
        return reserved.count(n) || topNames.count(n) || usedLocalNames.count(n);
    };
    std::string n = base;
    if (taken(n)) n = base + "_v";
    int k = 2;
    while (taken(n)) n = base + "_v" + std::to_string(k++);
    usedLocalNames.insert(n);
    return n;
}

std::string Translator::freshTemp(const std::string& stem) {
    for (;;) {
        std::string n = (stem.empty() ? "tmp" : stem) + std::to_string(tempCounter++);
        if (reserved.count(n) || topNames.count(n) || usedLocalNames.count(n) ||
            sourceIdentifiers.count(n)) continue;
        usedLocalNames.insert(n);
        return n;
    }
}

const VarDecl* Translator::localKey(const VarDecl* vd) const {
    auto it = paramAlias.find(vd);
    if (it != paramAlias.end()) return it->second;
    return vd;
}

void Translator::collectAddressTaken(const Stmt* body) {
    std::set<const VarDecl*> taken;
    AddrTakenVisitor v(taken);
    v.TraverseStmt(const_cast<Stmt*>(body));
    for (const VarDecl* vd : taken) {
        auto& info = locals[localKey(vd)];
        info.addressTaken = true;
    }
}

void Translator::collectIdentifiers(const Stmt* body) {
    IdentVisitor v(sourceIdentifiers);
    if (body) v.TraverseStmt(const_cast<Stmt*>(body));
}

void Translator::ensureFunctionLocals(const FunctionDecl* fd) {
    locals.clear();
    usedLocalNames.clear();
    sourceIdentifiers.clear();
    tempCounter = 0;
    collectIdentifiers(fd->getBody());
    // Walk all declarations in source order, assigning stable local names.
    paramAlias.clear();
    unsigned pidx = 0;
    const FunctionDecl* canonF = fd->getCanonicalDecl();
    for (const ParmVarDecl* pv : fd->parameters()) {
        paramAlias[pv] = pv;
        for (const FunctionDecl* r : canonF->redecls()) {
            if (pidx < r->param_size()) paramAlias[r->getParamDecl(pidx)] = pv;
        }
        ++pidx;
        LocalInfo info;
        std::string original = pv->getName().empty() ? ("arg" + std::to_string(pv->getFunctionScopeIndex())) : pv->getName().str();
        if (isRecordType(pv->getType()) || isArrayType(pv->getType())) {
            errorAtDecl(pv, "passing/returning records by value is not supported in v0.1");
        }
        if (pv->getType().isVolatileQualified()) {
            errorAtDecl(pv, "volatile parameter '" + original + "' is not supported");
        }
        checkValueType(pv->getType(), pv->getLocation(), "parameter");
        info.zname = sanitizeLocal(original);
        info.isStruct = isRecordType(pv->getType());
        info.isArray = false;
        locals[localKey(pv)] = info;
    }
    std::function<void(const Stmt*)> walk = [&](const Stmt* s) {
        if (!s) return;
        if (auto* ds = dyn_cast<DeclStmt>(s)) {
            for (const Decl* d : ds->decls()) {
                if (auto* vd = dyn_cast<VarDecl>(d)) {
                    if (!vd->isLocalVarDecl()) continue;
                    LocalInfo info;
                    std::string orig = vd->getName().str();
                    if (orig.empty()) orig = "tmpvar";
                    info.isStruct = isRecordType(vd->getType());
                    info.isArray = isArrayType(vd->getType());
                    if (vd->getStorageClass() == SC_Static) {
                        errorAtDecl(vd, "static local variable '" + orig + "' is not supported; use a top-level scalar variable");
                    }
                    if (vd->getType().isVolatileQualified()) {
                        errorAtDecl(vd, "volatile variable '" + orig + "' is not supported");
                    }
                    if (!checkValueType(vd->getType(), vd->getLocation(), "variable")) {
                        // Still create name to keep emitting diagnostics bounded.
                    }
                    info.zname = sanitizeLocal(orig);
                    locals[vd] = info;
                }
            }
        }
        for (const Stmt* ch : s->children()) walk(ch);
    };
    walk(fd->getBody());
    collectAddressTaken(fd->getBody());
    for (auto& pr : locals) {
        if (pr.second.addressTaken && floatKind(pr.first->getType()) != FloatKind::None) {
            errorAtDecl(pr.first, "taking the address of floating-point local '" +
                       pr.first->getNameAsString() + "' is not supported by Zincar (float pointers are unsupported)");
            pr.second.addressTaken = false;
        }
    }
    // Address-of locals used only as the destination of an optimized small
    // memcpy need no materialized stack slot.
    if (fd->getBody()) {
        AddrUseCounter auc(*this);
        auc.TraverseStmt(fd->getBody());
        std::map<const VarDecl*, int> eligible;
        // Count only memcpy calls that appear directly in statement position,
        // because emitExprStatement is the only site that applies the
        // address-free small-memcpy lowering. A nested memcpy (in an if
        // condition, an initializer, a return or another call argument) still
        // uses its return value/pointer, so the local keeps its slot.
        std::function<void(const Stmt*)> markStmts = [&](const Stmt* st) {
            if (!st) return;
            if (auto* ex = dyn_cast<Expr>(st)) {
                const Expr* stripped = ex->IgnoreParenImpCasts();
                while (auto* ew = dyn_cast<ExprWithCleanups>(stripped))
                    stripped = ew->getSubExpr()->IgnoreParenImpCasts();
                if (auto* ce = dyn_cast<CallExpr>(stripped)) {
                    if (const VarDecl* vd = smallMemcpyLocalTarget(ce)) eligible[localKey(vd)]++;
                }
                return;
            }
            if (isa<DeclStmt>(st) || isa<ReturnStmt>(st)) return;
            if (auto* cs = dyn_cast<CompoundStmt>(st)) {
                for (const Stmt* ch : cs->body()) markStmts(ch);
            } else if (auto* is = dyn_cast<IfStmt>(st)) {
                const Stmt* init = is->getInit();
                if (init) markStmts(init);
                markStmts(is->getThen());
                markStmts(is->getElse());
            } else if (auto* ws = dyn_cast<WhileStmt>(st)) {
                markStmts(ws->getBody());
            } else if (auto* ds = dyn_cast<DoStmt>(st)) {
                markStmts(ds->getBody());
            } else if (auto* fs = dyn_cast<ForStmt>(st)) {
                if (fs->getInit()) markStmts(fs->getInit());
                if (fs->getInc()) markStmts(fs->getInc());
                markStmts(fs->getBody());
            } else if (auto* ss = dyn_cast<SwitchStmt>(st)) {
                markStmts(ss->getBody());
            } else if (auto* sc = dyn_cast<SwitchCase>(st)) {
                markStmts(sc->getSubStmt());
            } else if (auto* as = dyn_cast<AttributedStmt>(st)) {
                markStmts(as->getSubStmt());
            }
        };
        markStmts(fd->getBody());
        for (auto& pr : locals) {
            auto itT = auc.total.find(pr.first);
            int nTotal = (itT != auc.total.end()) ? itT->second : 0;
            int nEligible = 0;
            auto itE = eligible.find(pr.first);
            if (itE != eligible.end()) nEligible = itE->second;
            // `total` counts every `&var` use (including the memcpy destination);
            // all uses may drop the materialized slot only when every one of them is
            // the destination of an eligible small memcpy.
            if (nEligible > 0 && nEligible == nTotal &&
                !pr.second.isStruct && !pr.second.isArray) {
                pr.second.addressTaken = false;
            }
        }
    }
    for (auto& pr : locals) {
        if (pr.second.isArray) continue;
        if (pr.second.addressTaken) pr.second.storageName = pr.second.zname;
    }
}

std::string Translator::commentBefore(const SourceLocation& loc) const {
    if (!SM || loc.isInvalid()) return "";
    SourceLocation exp = SM->getExpansionLoc(loc);
    PresumedLoc pl = SM->getPresumedLoc(exp);
    if (!pl.isValid()) return "";
    llvm::MemoryBufferRef buf = SM->getBufferOrFake(SM->getFileID(exp));
    const char* data = buf.getBufferStart();
    size_t off = SM->getFileOffset(exp);
    if (off > static_cast<size_t>(buf.getBufferSize())) return "";
    // Find the start of the line containing the declaration.
    size_t lineStart = off;
    while (lineStart > 0 && data[lineStart - 1] != '\n') --lineStart;
    size_t p = lineStart;
    std::vector<std::string> raw;
    bool inBlock = false;
    while (p > 0) {
        size_t end = p;
        while (end > 0 && (data[end - 1] == '\n' || data[end - 1] == '\r')) --end;
        size_t begin = end;
        while (begin > 0 && data[begin - 1] != '\n') --begin;
        std::string line(data + begin, data + end);
        std::string t = trimCopy(line);
        if (t.empty()) break;
        if (!inBlock) {
            if (t.rfind("//", 0) == 0) {
                raw.push_back(line);
                p = begin;
                continue;
            }
            if (t.size() >= 2 && t.compare(t.size() - 2, 2, "*/") == 0) {
                inBlock = true;
                raw.push_back(line);
                p = begin;
                if (t.find("/*") != std::string::npos) break;
                continue;
            }
            break;
        } else {
            raw.push_back(line);
            p = begin;
            if (t.find("/*") != std::string::npos) break;
            if (p == 0) { raw.clear(); break; }
        }
    }
    if (raw.empty()) return "";
    std::reverse(raw.begin(), raw.end());
    // If a block comment was not closed at its beginning, drop the prefix.
    std::ostringstream os;
    bool block = false;
    for (const std::string& r : raw) {
        std::string t = trimCopy(r);
        if (t.rfind("//", 0) == 0) { os << t << "\n"; continue; }
        if (!block && t.find("/*") != std::string::npos) block = true;
        if (!block) continue;
        std::string body = t;
        bool opens = false, closes = false;
        size_t op = body.find("/*");
        if (op != std::string::npos) { opens = true; body = body.substr(op + 2); }
        size_t cl = body.rfind("*/");
        if (cl != std::string::npos) { closes = true; body = body.substr(0, cl); }
        body = trimCopy(body);
        while (!body.empty() && body[0] == '*') {
            body = body.substr(1);
            if (!body.empty() && body[0] == ' ') body = body.substr(1);
            break;
        }
        if (body.empty()) os << "//\n";
        else os << "// " << body << "\n";
        if (closes) block = false;
        (void)opens;
    }
    return os.str();
}

// ---------------------------------------------------------------------------
// Function emission
// ---------------------------------------------------------------------------

void Translator::emitFunction(const FunctionDecl* fd, std::ostringstream& out) {
    curFunc = fd;
    locals.clear();
    usedLocalNames.clear();
    sourceIdentifiers.clear();
    tempCounter = 0;
    loopStack.clear();
    switchDepth = 0;
    floatEnvReported = false;
    if (fd->isVariadic()) {
        errorAtDecl(fd, "variadic function '" + fd->getNameAsString() + "' is not supported");
    }
    if (fd->hasAttr<StrictFPAttr>()) {
        errorAtDecl(fd, "floating-point environment or rounding-mode control (FENV_ACCESS/FENV_ROUND) is not supported");
        floatEnvReported = true;
    }
    bool isMainEntry = entrySet.count(fd) != 0 && fd->getNameAsString() == "main";
    if (isMainEntry) {
        if (isSupportedFloat(fd->getReturnType()) || floatKind(fd->getReturnType()) == FloatKind::Unsupported) {
            errorAtDecl(fd, "C main entry point cannot return a floating-point value in Zincar");
        }
        for (const ParmVarDecl* pv : fd->parameters()) {
            if (floatKind(pv->getType()) != FloatKind::None) {
                errorAtDecl(pv, "C main entry point cannot take floating-point parameters in Zincar");
            }
        }
    }
    ensureFunctionLocals(fd);
    auto fit = funcNames.find(fd);
    std::string name = (fit == funcNames.end()) ? fd->getNameAsString() : fit->second;
    bool isPublic = entrySet.count(fd) != 0;
    std::string retType;
    bool isVoid = isVoidType(fd->getReturnType());
    if (!isVoid) {
        if (isRecordType(fd->getReturnType())) {
            errorAtDecl(fd, "returning a record by value is not supported in v0.1");
            retType = "i64";
        } else if (!checkValueType(fd->getReturnType(), fd->getLocation(), "return")) {
            retType = "i64";
        } else {
            retType = zincarType(fd->getReturnType());
        }
    }
    // Keep the canonical, collision-checked C spelling in the signature.
    // Only writable/address-taken parameters get a distinct local name.
    std::vector<std::string> sigNames;
    for (const ParmVarDecl* pv : fd->parameters())
        sigNames.push_back(locals.at(localKey(pv)).zname);
    std::string comment = commentBefore(fd->getLocation());
    if (!comment.empty()) {
        out << comment;
    }
    out << (isPublic ? "pub " : "") << "fn " << name << "(";
    for (size_t i = 0; i < fd->parameters().size(); ++i) {
        const ParmVarDecl* pv = fd->parameters()[i];
        if (i) out << ", ";
        std::string pt = zincarType(pv->getType());
        if (pt.empty()) pt = "i64";
        out << sigNames[i] << ": " << pt;
    }
    out << ")";
    if (!isVoid) out << " " << retType;
    out << " {\n";

    // Determine which parameters are assigned/address-taken so read-only Zincar
    // parameters can be used directly on hot paths.
    std::set<const VarDecl*> modified;
    ModifiedParamVisitor mpv(modified);
    if (fd->getBody()) mpv.TraverseStmt(fd->getBody());

    for (size_t i = 0; i < fd->parameters().size(); ++i) {
        const ParmVarDecl* pv = fd->parameters()[i];
        auto& info = locals[localKey(pv)];
        std::string pt = zincarType(pv->getType());
        if (pt.empty()) pt = "i64";
        bool needCopy = modified.count(pv) || info.addressTaken;
        if (needCopy) {
            if (info.isArray) {
                errorAtDecl(pv, "array parameter copy is not supported");
                continue;
            }
            info.zname = sanitizeLocal(sigNames[i] + "_local");
            if (info.addressTaken) {
                unsigned sizeBytes = Ctx->getTypeSize(pv->getType()) / 8;
                if (sizeBytes == 0) sizeBytes = 8;
                std::string star = "*" + pt;
                out << "    let " << info.zname << ": " << star << " = alloc(" << sizeBytes << ");\n";
                out << "    " << info.zname << "[0] = " << sigNames[i] << ";\n";
                info.storageName = info.zname;
            } else {
                out << "    var " << info.zname << ": " << pt << " = " << sigNames[i] << ";\n";
            }
        }
    }

    // Store current signature/local info for body expression lookup.
    std::vector<std::string> pre;
    if (fd->getBody()) {
        if (auto* block = dyn_cast<CompoundStmt>(fd->getBody())) {
            for (const Stmt* child : block->body()) emitStmt(child, 1, out);
        } else {
            emitStmt(fd->getBody(), 1, out);
        }
    }
    out << "}\n\n";
    curFunc = nullptr;
}

void Translator::emitStructsAndConsts(std::ostringstream& out) {
    // Enum constants, in source order of the used enum declarations.
    std::vector<std::pair<const EnumDecl*, std::vector<const EnumConstantDecl*>>> enums(
        usedEnums.begin(), usedEnums.end());
    auto locKey = [&](const Decl* d) {
        PresumedLoc pl = SM->getPresumedLoc(SM->getExpansionLoc(d->getLocation()));
        return std::make_tuple(std::string(pl.isValid() ? pl.getFilename() : ""),
                               pl.isValid() ? pl.getLine() : 0,
                               pl.isValid() ? pl.getColumn() : 0);
    };
    std::sort(enums.begin(), enums.end(), [&](const auto& a, const auto& b) {
        return locKey(a.first) < locKey(b.first);
    });
    bool anyConst = false;
    for (const auto& pr : enums) {
        if (pr.first->enumerators().empty()) continue;
        if (!anyConst) { out << "// C enum constants (enum types are represented by their integer type).\n"; anyConst = true; }
        for (const EnumConstantDecl* ec : pr.first->enumerators()) {
            auto it = enumConstNames.find(ec);
            if (it == enumConstNames.end()) continue;
            QualType et = pr.first->getTypeForDecl()
                ? QualType(pr.first->getTypeForDecl(), 0) : ec->getType();
            IntInfo ei;
            std::string zt = zincarIntType(et);
            if (zt.empty()) {
                intInfo(ec->getType(), ei);
                zt = zincarIntType(ec->getType());
            } else {
                intInfo(et, ei);
            }
            if (zt.empty()) zt = "i64";
            llvm::APSInt val = ec->getInitVal();
            llvm::APInt bits = val.extOrTrunc(ei.bits ? ei.bits : 64);
            std::string lit;
            if (ei.isUnsigned) {
                uint64_t raw = static_cast<uint64_t>(bits.getZExtValue());
                if (ei.bits == 64 && raw > static_cast<uint64_t>(INT64_MAX))
                    lit = std::to_string(raw) + "u64";
                else
                    lit = std::to_string(raw);
            } else {
                if (ei.bits < 64) bits = bits.sext(64);
                int64_t sv = static_cast<int64_t>(bits.getZExtValue());
                if (sv == INT64_MIN) lit = "-9223372036854775808i64";
                else lit = std::to_string(sv);
            }
            out << "pub const " << it->second << ": " << zt << " = " << lit << ";\n";
        }
    }
    if (anyConst) out << "\n";

    for (const RecordDecl* rd : orderedRecords) {
        auto it = recordNames.find(rd);
        if (it == recordNames.end()) continue;
        out << "// C struct " << rd->getNameAsString() << " (layout checked against C on the selected target).\n";
        out << "pub struct " << it->second << " {\n";
        for (const FieldDecl* fd : rd->fields()) {
            std::string ft = zincarType(fd->getType());
            if (ft.empty()) ft = "i64";
            out << "    " << fieldName(fd) << ": " << ft << ",\n";
        }
        out << "}\n\n";
    }

    for (const VarDecl* vd : orderedGlobals) {
        auto it = globalNames.find(vd);
        if (it == globalNames.end()) continue;
        if (vd->getType().isVolatileQualified()) {
            errorAtDecl(vd, "volatile global variable '" + vd->getNameAsString() + "' is not supported");
            continue;
        }
        if (vd->getType()->isFloatingType() || vd->getType()->isAnyComplexType() ||
            (vd->getType()->isPointerType() &&
             (pointeeOf(vd->getType())->isFloatingType() || pointeeOf(vd->getType())->isAnyComplexType()))) {
            errorAtDecl(vd, "floating-point global variable '" + vd->getNameAsString() +
                            "' is not supported by Zincar (ordinary f32/f64 globals are unavailable)");
            continue;
        }
        IntInfo info;
        if (!intInfo(vd->getType(), info)) {
            errorAtDecl(vd, "C global variable '" + vd->getNameAsString() + "' is not a scalar supported by Zincar globals");
            continue;
        }
        std::string zt = zincarIntType(vd->getType());
        std::string lit;
        if (const Expr* init = vd->getInit()) {
            Expr::EvalResult er;
            if (!init->EvaluateAsInt(er, *Ctx) || !er.Val.isInt()) {
                errorAtDecl(vd, "global variable '" + vd->getNameAsString() + "' initializer is not a compile-time integer constant");
                lit = "0";
            } else {
                llvm::APInt v = er.Val.getInt().extOrTrunc(info.bits);
                if (info.isUnsigned) v = v.zext(64); else v = v.sext(64);
                uint64_t raw = static_cast<uint64_t>(v.getZExtValue());
                if (info.isUnsigned && info.bits == 64 && raw > static_cast<uint64_t>(INT64_MAX))
                    lit = std::to_string(raw) + "u64";
                else
                    lit = emitBitPattern(raw);
            }
        } else {
            lit = "0";
        }
        std::string vis = (vd->getStorageClass() == SC_Static) ? "" : "pub ";
        out << vis << "var " << it->second << ": " << zt << " = " << lit << ";\n";
    }
    if (!orderedGlobals.empty()) out << "\n";
}

void Translator::emitVarDecl(const VarDecl* vd, int depth, std::ostringstream& out) {
    auto it = locals.find(vd);
    if (it == locals.end()) return;
    LocalInfo info = it->second;
    std::string ind = indent(depth);
    std::vector<std::string> pre;
    Val initVal;
    bool hasInit = vd->getInit() != nullptr;
    const Expr* init = vd->getInit();
    // Unwrap scalar brace initializer {x}.
    if (init) {
        if (auto* il = dyn_cast<InitListExpr>(init)) {
            if (il->getNumInits() == 1 && !isArrayType(vd->getType()) && !isRecordType(vd->getType())) {
                init = il->getInit(0);
            }
        }
    }

    if (info.isArray) {
        QualType at = vd->getType().getCanonicalType();
        const ConstantArrayType* cat = dyn_cast<ConstantArrayType>(at);
        if (!cat) {
            errorAtDecl(vd, "variable-length or incomplete array '" + vd->getNameAsString() + "' is not supported");
            return;
        }
        QualType elem = cat->getElementType();
        IntInfo ei;
        if (!intInfo(elem, ei)) {
            errorAtDecl(vd, "array element type '" + elem.getAsString() + "' is not a scalar supported by Zincar [N]T");
            return;
        }
        std::string zt = zincarType(vd->getType());
        if (zt.empty()) { errorAtDecl(vd, "unsupported array type"); return; }
        // Use Clang's semantic initializer list: designated elements are
        // already in index order and omitted slots are zero-initialized.
        // Cap newly padded literals to avoid inflating large sparse tables.
        // Initializers with effects retain the write path below.
        constexpr uint64_t maxPaddedLiteral = 32;
        if (const auto* list = dyn_cast_or_null<InitListExpr>(init)) {
            const uint64_t size = cat->getSize().getZExtValue();
            const unsigned explicitCount = list->getNumInits();
            if (explicitCount != 0 && explicitCount <= size &&
                (explicitCount == size || size <= maxPaddedLiteral)) {
                std::string values;
                bool literal = true;
                for (uint64_t i = 0; i < size; ++i) {
                    const Expr* item = i < explicitCount ? list->getInit(i) : nullptr;
                    const bool omitted = !item || isa<ImplicitValueInitExpr>(item);
                    if (omitted && size > maxPaddedLiteral) {
                        literal = false;
                        break;
                    }
                    long long value = 0;
                    if (!omitted && (hasSideEffects(item) || !tryEvalInt(item, value) ||
                                     (ei.isUnsigned && value < 0) || value == INT64_MIN)) {
                        literal = false;
                        break;
                    }
                    if (!values.empty()) values += ", ";
                    values += ei.isBool ? (value == 0 ? "false" : "true") : std::to_string(value);
                }
                if (literal) {
                    out << ind << "var " << info.zname << ": " << zt << " = [" << values << "];\n";
                    return;
                }
            }
        }
        out << ind << "var " << info.zname << ": " << zt << " = [];\n";
        if (!hasInit) return;
        if (auto* sl = dyn_cast<StringLiteral>(init)) {
            if (!elem->isIntegerType() || Ctx->getTypeSize(elem) != 8) {
                errorAtDecl(vd, "string literal initializer requires a char array");
                return;
            }
            std::string bytes = sl->getBytes().str();
            unsigned long long n = cat->getSize().getZExtValue();
            for (size_t i = 0; i < bytes.size() && i < n; ++i) {
                unsigned b = static_cast<unsigned char>(bytes[i]);
                out << ind << info.zname << "[" << i << "] = " << b << ";\n";
            }
            return;
        }
        if (auto* il = dyn_cast<InitListExpr>(init)) {
            if (il->getNumInits() > static_cast<size_t>(cat->getSize().getZExtValue())) {
                errorAtDecl(vd, "too many initializers for array");
                return;
            }
            for (unsigned i = 0; i < il->getNumInits(); ++i) {
                const Expr* ei = il->getInit(i);
                if (!ei) continue;
                if (isa<ImplicitValueInitExpr>(ei)) continue;
                std::vector<std::string> p;
                Val v = emitExpr(ei, p);
                std::string conv = convertTo(v, elem, p, ei->getExprLoc());
                for (const auto& ps : p) out << ind << ps << "\n";
                out << ind << info.zname << "[" << i << "] = " << normalizeExpression(conv) << ";\n";
            }
            return;
        }
        errorAtDecl(vd, "unsupported array initializer; use an initializer list or string literal");
        return;
    }

    if (info.isStruct) {
        const RecordDecl* rd = recordOf(vd->getType());
        if (!rd) { errorAtDecl(vd, "unknown record type"); return; }
        auto rit = recordNames.find(rd);
        if (rit == recordNames.end()) { errorAtDecl(vd, "unregistered record type"); return; }
        unsigned sizeBytes = Ctx->getTypeSize(vd->getType()) / 8;
        out << ind << "let " << info.zname << ": *self::" << rit->second << " = alloc(" << sizeBytes << ");\n";
        // Deterministic zero initialization for C's indeterminate object.
        for (const FieldDecl* fd : rd->fields()) {
            std::string fname = fieldName(fd);
            out << ind << info.zname << "." << fname << " = 0;\n";
        }
        if (hasInit) {
            if (auto* il = dyn_cast<InitListExpr>(init)) {
                unsigned idx = 0;
                for (const FieldDecl* fd : rd->fields()) {
                    if (idx >= il->getNumInits()) break;
                    const Expr* fe = il->getInit(idx++);
                    if (!fe || isa<ImplicitValueInitExpr>(fe)) continue;
                    std::vector<std::string> p;
                    Val v = emitExpr(fe, p);
                    std::string conv = convertTo(v, fd->getType(), p, fe->getExprLoc());
                    for (const auto& ps : p) out << ind << ps << "\n";
                    out << ind << info.zname << "." << fieldName(fd) << " = " << normalizeExpression(conv) << ";\n";
                }
            } else {
                errorAtDecl(vd, "struct copy initialization is not supported in v0.1; initialize fields explicitly");
            }
        }
        return;
    }

    // Scalar / pointer / enum / supported floating-point local.
    IntInfo ii; bool ptr = isPointerType(vd->getType());
    FloatKind fk = floatKind(vd->getType());
    bool isFloat = (fk == FloatKind::F32 || fk == FloatKind::F64);
    if (!intInfo(vd->getType(), ii) && !ptr && !isFloat) {
        if (fk != FloatKind::Unsupported)
            errorAtDecl(vd, "unsupported local type '" + vd->getType().getAsString() + "'");
        return;
    }
    std::string zt = zincarType(vd->getType());
    if (zt.empty()) { errorAtDecl(vd, "unsupported local type"); return; }
    std::string initCode;
    if (isFloat) initCode = floatZeroLiteral(vd->getType());
    else initCode = (ptr || !ii.isBool) ? "0" : "false";
    if (hasInit) {
        Val v = emitExpr(init, pre);
        initCode = normalizeExpression(convertTo(v, vd->getType(), pre, vd->getLocation()));
        for (const auto& ps : pre) out << ind << ps << "\n";
    }
    if (info.addressTaken) {
        unsigned sizeBytes = Ctx->getTypeSize(vd->getType()) / 8;
        if (sizeBytes == 0) sizeBytes = 8;
        out << ind << "let " << info.zname << ": *" << zt << " = alloc(" << sizeBytes << ");\n";
        out << ind << info.zname << "[0] = " << initCode << ";\n";
    } else {
        out << ind << "var " << info.zname << ": " << zt << " = " << initCode << ";\n";
    }
}

void Translator::emitDeclStmt(const DeclStmt* ds, int depth, std::ostringstream& out) {
    for (const Decl* d : ds->decls()) {
        if (auto* vd = dyn_cast<VarDecl>(d)) emitVarDecl(vd, depth, out);
        else if (auto* td = dyn_cast<TypedefDecl>(d)) { (void)td; /* resolved by Clang types */ }
        else if (isa<RecordDecl>(d) || isa<EnumDecl>(d)) { /* local tag declarations unsupported when needed */ }
    }
}

void Translator::emitStmtToPre(const Stmt* s, std::vector<std::string>& pre, int depth) {
    std::ostringstream tmp;
    emitStmt(s, depth, tmp);
    std::string text = tmp.str();
    // Remove a trailing newline; keep multi-line blocks intact.
    if (!text.empty() && text.back() == '\n') text.pop_back();
    if (!text.empty()) pre.push_back(text);
}

SourceWriter::Assignment Translator::lowerAssignmentStatement(const BinaryOperator* bo,
                                                             std::vector<std::string>& pre) {
    const Expr* lhs = bo->getLHS();
    const Expr* rhs = bo->getRHS();
    Val target = emitLValue(lhs, pre, hasSideEffects(rhs));
    Val value = emitExpr(rhs, pre);
    return {normalizeExpression(target.code),
            normalizeExpression(convertTo(value, lhs->getType(), pre, rhs->getExprLoc()))};
}

void Translator::emitExprStatement(const Expr* e, int depth, std::ostringstream& out) {
    const std::string ind = indent(depth);
    const Expr* ex = e->IgnoreParenImpCasts();
    while (auto* ew = dyn_cast<ExprWithCleanups>(ex)) ex = ew->getSubExpr()->IgnoreParenImpCasts();
    if (auto* ce0 = dyn_cast<CallExpr>(ex)) {
        std::vector<std::string> mp;
        if (tryEmitSmallMemcpyToLocal(ce0, mp)) {
            for (const auto& p : mp) out << ind << p << "\n";
            return;
        }
    }
    // Direct assignment / compound assignment / increment statements preserve
    // natural code shape and avoid an unused result temporary.
    if (auto* bo = dyn_cast<BinaryOperator>(ex)) {
        if (bo->isAssignmentOp()) {
            if (isa<CompoundAssignOperator>(bo)) {
                std::vector<std::string> pre;
                emitExpr(ex, pre, true);
                for (const auto& p : pre) out << p << "\n";
                return;
            }
            std::vector<std::string> pre;
            auto assignment = lowerAssignmentStatement(bo, pre);
            for (const auto& p : pre) out << p << "\n";
            out << ind << SourceWriter::assignment(assignment) << ";\n";
            return;
        }
    }
    if (auto* uo = dyn_cast<UnaryOperator>(ex)) {
        if (uo->isIncrementDecrementOp()) {
            std::vector<std::string> pre;
            emitIncDec(uo, pre, true);
            for (const auto& p : pre) out << p << "\n";
            return;
        }
    }
    if (auto* comma = dyn_cast<BinaryOperator>(ex)) {
        if (comma->getOpcode() == BO_Comma) {
            emitExprStatement(comma->getLHS(), depth, out);
            emitExprStatement(comma->getRHS(), depth, out);
            return;
        }
    }
    if (auto* cast = dyn_cast<CStyleCastExpr>(ex)) {
        if (cast->getCastKind() == CK_ToVoid) {
            emitExprStatement(cast->getSubExpr(), depth, out);
            return;
        }
    }
    if (auto* ce = dyn_cast<CallExpr>(ex)) {
        const FunctionDecl* callee = ce->getDirectCallee();
        if (callee && callee->getName() == "__builtin_assume") return;
        if (callee && callee->getName() == "__builtin_unreachable") {
            out << ind << "panic(\"unreachable\");\n";
            return;
        }
        if (callee) {
            llvm::StringRef helper;
            if (isKnownBuiltinName(callee->getName(), helper)) {
                // handled by emitCall, fall through
            }
        }
    }
    if (auto* gccAsm = dyn_cast<GCCAsmStmt>(ex)) {
        (void)gccAsm;
        return; // handled with diagnostics in emitExpr
    }
    std::vector<std::string> pre;
    Val v = emitExpr(e, pre);
    for (const auto& p : pre) out << p << "\n";
    if (v.noCode || v.code.empty()) return;
    // Null statement expressions need no code generation.
    if (isa<NullStmt>(e)) return;
    if (isSupportedFloat(v.qt)) {
        // Zincar float operations require a typed destination; evaluate a
        // discarded C float expression into a temporary to preserve its side
        // effects and value computation without using a mixed-type context.
        std::string zt = zincarType(v.qt);
        std::string tmp = freshTemp("discard");
        out << ind << "let " << tmp << ": " << zt << " = "
            << normalizeExpression(v.code) << ";\n";
        return;
    }
    out << ind << normalizeExpression(v.code) << ";\n";
}

void Translator::emitStmt(const Stmt* s, int depth, std::ostringstream& out) {
    if (!s) return;
    const std::string ind = indent(depth);
    if (auto* cs = dyn_cast<CompoundStmt>(s)) {
        bool any = false;
        for (const Stmt* ch : cs->body()) {
            if (!isa<NullStmt>(ch)) { any = true; break; }
        }
        if (!any) return;
        // Blocks are emitted without extra nested braces when they are already
        // introduced by a control construct; emitStmt is always called for an
        // explicit statement block here.
        out << ind << "{\n";
        std::vector<std::string> dummy;
        for (const Stmt* ch : cs->body()) emitStmt(ch, depth + 1, out);
        out << ind << "}\n";
        return;
    }
    if (auto* ds = dyn_cast<DeclStmt>(s)) { emitDeclStmt(ds, depth, out); return; }
    if (auto* es = dyn_cast<Expr>(s)) { emitExprStatement(es, depth, out); return; }
    if (auto* rs = dyn_cast<ReturnStmt>(s)) {
        if (!rs->getRetValue()) { out << ind << "return;\n"; return; }
        std::vector<std::string> pre;
        Val v = emitExpr(rs->getRetValue(), pre);
        QualType rqt = curFunc ? curFunc->getReturnType() : rs->getRetValue()->getType();
        std::string conv = convertTo(v, rqt, pre, rs->getRetValue()->getExprLoc());
        for (const auto& p : pre) out << p << "\n";
        if (v.noCode) { out << ind << "return;\n"; return; }
        out << ind << "return " << normalizeExpression(conv) << ";\n";
        return;
    }
    if (auto* is = dyn_cast<IfStmt>(s)) {
        const Expr* cond = is->getCond();
        long long cv = 0;
        if (tryEvalPureInt(cond, cv)) {
            const Stmt* chosen = cv != 0 ? is->getThen() : is->getElse();
            if (chosen) {
                bool flattened = false;
                if (auto* block = dyn_cast<CompoundStmt>(chosen)) {
                    bool hasDirectDecl = false;
                    for (const Stmt* ch : block->body())
                        if (isa<DeclStmt>(ch)) { hasDirectDecl = true; break; }
                    if (!hasDirectDecl) {
                        for (const Stmt* ch : block->body()) emitStmt(ch, depth, out);
                        flattened = true;
                    }
                }
                if (!flattened) emitStmt(chosen, depth, out);
            }
            return;
        }
        // An assertion lowered to __builtin_assume has no runtime statement;
        // a side-effect-free condition with an empty body is a no-op too.
        if (!is->getElse() && !hasSideEffects(cond)) {
            std::function<bool(const Stmt*)> hasCode = [&](const Stmt* st) -> bool {
                if (!st) return false;
                if (isa<NullStmt>(st)) return false;
                if (auto* cs = dyn_cast<CompoundStmt>(st)) {
                    for (const Stmt* ch : cs->body()) if (hasCode(ch)) return true;
                    return false;
                }
                if (auto* as = dyn_cast<AttributedStmt>(st)) return hasCode(as->getSubStmt());
                if (auto* ex = dyn_cast<Expr>(st)) {
                    if (auto* ce = dyn_cast<CallExpr>(ex->IgnoreParenImpCasts())) {
                        const FunctionDecl* callee = ce->getDirectCallee();
                        if (callee && callee->getName() == "__builtin_assume") return false;
                    }
                    return true;
                }
                return true;
            };
            if (!hasCode(is->getThen())) return;
        }
        std::vector<std::string> pre;
        std::string c = emitCondition(cond, pre);
        for (const auto& p : pre) out << p << "\n";
        out << ind << "if (" << c << ") ";
        // emit block inline to keep else attached nicely
        if (auto* thenBlock = dyn_cast<CompoundStmt>(is->getThen())) {
            out << "{\n";
            for (const Stmt* ch : thenBlock->body()) emitStmt(ch, depth + 1, out);
            out << ind << "}";
        } else {
            out << "{\n"; emitStmt(is->getThen(), depth + 1, out); out << ind << "}";
        }
        if (is->getElse()) {
            out << " else ";
            if (auto* elseIf = dyn_cast<IfStmt>(is->getElse())) {
                // else-if chain
                out << "\n";
                emitStmt(elseIf, depth, out);
                return;
            }
            if (auto* elseBlock = dyn_cast<CompoundStmt>(is->getElse())) {
                out << "{\n";
                for (const Stmt* ch : elseBlock->body()) emitStmt(ch, depth + 1, out);
                out << ind << "}";
            } else {
                out << "{\n"; emitStmt(is->getElse(), depth + 1, out); out << ind << "}";
            }
        }
        out << "\n";
        return;
    }
    if (isa<WhileStmt>(s) || isa<DoStmt>(s) || isa<ForStmt>(s)) {
        SourceWriter writer(out);
        auto emitBody = [&](const Stmt* body, int inner) {
            if (auto* block = dyn_cast<CompoundStmt>(body)) {
                for (const Stmt* child : block->body()) emitStmt(child, inner, out);
            } else {
                emitStmt(body, inner, out);
            }
        };
        auto lowerTest = [&](const Expr* condition) {
            SourceWriter::LoopTest test;
            test.condition = condition ? emitCondition(condition, test.prelude) : "1";
            return test;
        };
        if (auto* ws = dyn_cast<WhileStmt>(s)) {
            long long wc = 0;
            bool wconst = tryEvalPureInt(ws->getCond(), wc);
            if (wconst && wc == 0) return;
            loopStack.push_back({ws, nullptr, false});
            if (wconst) {
                writer.whileLoop(depth, "1", [&](int inner) { emitBody(ws->getBody(), inner); });
            } else {
                auto test = lowerTest(ws->getCond());
                writer.preTestLoop(depth, test, [&](int inner) { emitBody(ws->getBody(), inner); });
            }
            loopStack.pop_back();
            return;
        }
        if (auto* ds = dyn_cast<DoStmt>(s)) {
            // A targeting continue must test the condition even when it
            // bypasses the body tail. A nested loop owns its own continue.
            std::function<bool(const Stmt*)> hasLoopContinue = [&](const Stmt* st) -> bool {
                if (!st) return false;
                if (isa<ContinueStmt>(st)) return true;
                if (isa<WhileStmt>(st) || isa<ForStmt>(st) || isa<DoStmt>(st)) return false;
                for (const Stmt* ch : st->children()) {
                    if (hasLoopContinue(ch)) return true;
                }
                return false;
            };
            std::function<bool(const Stmt*)> hasLoopBreak = [&](const Stmt* st) -> bool {
                if (!st) return false;
                if (isa<BreakStmt>(st)) return true;
                if (isa<WhileStmt>(st) || isa<ForStmt>(st) || isa<DoStmt>(st) ||
                    isa<SwitchStmt>(st)) return false;
                for (const Stmt* ch : st->children()) {
                    if (hasLoopBreak(ch)) return true;
                }
                return false;
            };
            long long dc = 0;
            bool dconst = tryEvalPureInt(ds->getCond(), dc);
            bool hasCont = hasLoopContinue(ds->getBody());
            bool hasBrk = hasLoopBreak(ds->getBody());
            loopStack.push_back({ds, nullptr, false});
            using PreludePrefix = SourceWriter::PreludePrefix;
            if (dconst && dc == 0 && !hasCont && !hasBrk) {
                // do { body } while (0): run the body once. Keep the block when
                // it declares locals so their scope is preserved.
                if (auto* block = dyn_cast<CompoundStmt>(ds->getBody())) {
                    bool hasDirectDecl = false;
                    for (const Stmt* ch : block->body())
                        if (isa<DeclStmt>(ch)) { hasDirectDecl = true; break; }
                    if (hasDirectDecl) {
                        emitStmt(block, depth, out);
                    } else {
                        for (const Stmt* ch : block->body()) emitStmt(ch, depth, out);
                    }
                } else {
                    emitStmt(ds->getBody(), depth, out);
                }
            } else if (dconst && dc != 0) {
                writer.whileLoop(depth, "1", [&](int inner) { emitBody(ds->getBody(), inner); });
            } else if (dconst && dc == 0 && !hasCont) {
                writer.whileLoop(depth, "1", [&](int inner) {
                    emitBody(ds->getBody(), inner);
                    out << indent(inner) << "break;\n";
                });
            } else if (dconst && dc == 0) {
                std::string flag = freshTemp("first");
                writer.declareFirstIteration(depth, flag);
                writer.whileLoop(depth, "1", [&](int inner) {
                    writer.ifZero(inner, flag, [&](int guard) {
                        out << indent(guard) << "break;\n";
                    });
                    writer.clearFirstIteration(inner, flag);
                    emitBody(ds->getBody(), inner);
                });
            } else if (!hasCont) {
                writer.whileLoop(depth, "1", [&](int inner) {
                    emitBody(ds->getBody(), inner);
                    writer.breakUnless(inner, lowerTest(ds->getCond()), PreludePrefix::Indent);
                });
            } else {
                std::string flag = freshTemp("first");
                writer.declareFirstIteration(depth, flag);
                writer.whileLoop(depth, "1", [&](int inner) {
                    writer.ifZero(inner, flag, [&](int guard) {
                        writer.breakUnless(guard, lowerTest(ds->getCond()), PreludePrefix::Indent);
                    });
                    writer.clearFirstIteration(inner, flag);
                    emitBody(ds->getBody(), inner);
                });
            }
            loopStack.pop_back();
            return;
        }
        auto* fs = cast<ForStmt>(s);
        const Stmt* init = fs->getInit();
        const Expr* condition = fs->getCond();
        const Expr* update = fs->getInc();
        long long fcount = 0;
        bool fconst = condition && tryEvalPureInt(condition, fcount);
        bool condAlwaysTrue = fconst && fcount != 0;
        if (fconst && fcount == 0) {
            if (init) {
                if (isa<DeclStmt>(init)) {
                    out << ind << "{\n";
                    emitStmt(init, depth + 1, out);
                    out << ind << "}\n";
                } else {
                    emitStmt(init, depth, out);
                }
            }
            return;
        }

        // Only header forms with one ordinary local declaration/store can
        // stay a for, and none may require separate preparatory statements.
        const VarDecl* counter = nullptr;
        if (auto* declaration = dyn_cast_or_null<DeclStmt>(init)) {
            if (declaration->isSingleDecl()) {
                auto* candidate = dyn_cast<VarDecl>(declaration->getSingleDecl());
                if (candidate && candidate->getInit() &&
                    isa<IntegerLiteral>(candidate->getInit()->IgnoreParenImpCasts())) {
                    auto local = locals.find(localKey(candidate));
                    IntInfo info;
                    if (local != locals.end() && local->second.storageName.empty() &&
                        intInfo(candidate->getType(), info) && !info.isBool) counter = candidate;
                }
            }
        }
        auto ordinaryLocal = [&](const Expr* e) {
            if (auto* ref = dyn_cast<DeclRefExpr>(e->IgnoreParenImpCasts())) {
                if (auto* target = dyn_cast<VarDecl>(ref->getDecl())) {
                    auto local = locals.find(localKey(target));
                    IntInfo info;
                    return local != locals.end() && local->second.storageName.empty() &&
                           intInfo(target->getType(), info) && !info.isBool;
                }
            }
            return false;
        };
        auto directAssignment = [&](const Stmt* stmt) -> const BinaryOperator* {
            if (const auto* expr = dyn_cast_or_null<Expr>(stmt)) {
                if (auto* assign = dyn_cast<BinaryOperator>(expr->IgnoreParenImpCasts())) {
                    if (assign->getOpcode() == BO_Assign && ordinaryLocal(assign->getLHS())) return assign;
                }
            }
            return nullptr;
        };
        const auto* initStore = directAssignment(init);
        const auto* updateStore = directAssignment(update);
        const UnaryOperator* simpleUpdate = nullptr;
        if (update) {
            if (auto* candidate = dyn_cast<UnaryOperator>(update->IgnoreParenImpCasts())) {
                if (candidate->isIncrementDecrementOp() && ordinaryLocal(candidate->getSubExpr()))
                    simpleUpdate = candidate;
            }
        }

        auto emitFallback = [&](const SourceWriter::LoopTest& test, int loopDepth) {
            loopStack.push_back({fs, update, update != nullptr});
            writer.preTestLoop(loopDepth, test, [&](int inner) {
                emitBody(fs->getBody(), inner);
                if (update) emitExprStatement(update, inner, out);
            });
            loopStack.pop_back();
        };
        if ((!init || counter || initStore) && (!update || simpleUpdate || updateStore)) {
            SourceWriter::ForInitializer initializer;
            std::vector<std::string> initializerPrelude;
            if (counter) {
                Val val = emitExpr(counter->getInit(), initializerPrelude);
                initializer = SourceWriter::Variable{locals.at(localKey(counter)).zname,
                    zincarType(counter->getType()),
                    normalizeExpression(convertTo(val, counter->getType(), initializerPrelude, counter->getLocation()))};
            } else if (initStore) {
                initializer = lowerAssignmentStatement(initStore, initializerPrelude);
            }
            auto test = lowerTest(condition);
            if (condAlwaysTrue) { test.condition = "1"; test.prelude.clear(); }
            SourceWriter::Assignment assignment;
            std::vector<std::string> updatePrelude;
            if (simpleUpdate) emitIncDec(simpleUpdate, updatePrelude, true, &assignment);
            else if (updateStore) assignment = lowerAssignmentStatement(updateStore, updatePrelude);
            if (test.prelude.empty() && initializerPrelude.empty() && updatePrelude.empty()) {
                // Zincar's own for executes its update on continue. Appending
                // a second update in ContinueStmt would change C behavior.
                loopStack.push_back({fs, nullptr, false});
                writer.forLoop(depth, initializer,
                               (condition && !condAlwaysTrue) ? std::string_view(test.condition) : std::string_view{},
                               update ? &assignment : nullptr,
                               [&](int inner) { emitBody(fs->getBody(), inner); });
                loopStack.pop_back();
                return;
            }
            // No target header can contain the prerequisite statements.
            // Retain the established block/while path and evaluate the test
            // prelude at every iteration, not just when entering the loop.
            out << ind << "{\n";
            if (initStore) {
                for (const auto& step : initializerPrelude) out << step << "\n";
                out << indent(depth + 1)
                    << SourceWriter::assignment(std::get<SourceWriter::Assignment>(initializer)) << ";\n";
            } else if (init) {
                emitStmt(init, depth + 1, out);
            }
            emitFallback(test, depth + 1);
            out << ind << "}\n";
            return;
        }

        out << ind << "{\n";
        int loopDepth = depth + 1;
        if (init) emitStmt(init, loopDepth, out);
        auto test = lowerTest(condition);
        if (condAlwaysTrue) { test.condition = "1"; test.prelude.clear(); }
        emitFallback(test, loopDepth);
        out << ind << "}\n";
        return;
    }
    if (auto* ss = dyn_cast<SwitchStmt>(s)) {
        // Lowered in expr/statement helper below.
        std::vector<std::string> pre;
        Val sv = emitExpr(ss->getCond(), pre);
        // Convert to the controlling expression's own promoted type, not to
        // signed int: converting an unsigned 32-bit subject to int changes the
        // value of cases >= 2^31 and makes them fail to match.
        QualType condType = ss->getCond()->getType();
        std::string subj = normalizeExpression(convertTo(sv, condType, pre, ss->getCond()->getExprLoc()));
        for (const auto& p : pre) out << p << "\n";
        struct CaseGroup {
            std::vector<const SwitchCase*> labels;
            std::vector<const Stmt*> body;
        };
        std::vector<CaseGroup> groups;
        const auto* body = dyn_cast<CompoundStmt>(ss->getBody());
        if (!body) { error(ss->getBeginLoc(), "unsupported switch body"); return; }
        // Clang nests adjacent labels in getSubStmt(). It also places a
        // label after an explicit null statement as a sibling. Both forms
        // share one body; a nonempty body still creates a separate group.
        for (const Stmt* ch : body->body()) {
            if (auto* label = dyn_cast<SwitchCase>(ch)) {
                if (groups.empty() || !groups.back().body.empty()) groups.emplace_back();
                const Stmt* sub = label;
                while (const auto* nested = dyn_cast_or_null<SwitchCase>(sub)) {
                    groups.back().labels.push_back(nested);
                    sub = nested->getSubStmt();
                }
                if (sub && !isa<NullStmt>(sub)) groups.back().body.push_back(sub);
            } else if (!groups.empty() && !isa<NullStmt>(ch)) {
                groups.back().body.push_back(ch);
            }
        }
        auto stmtEndsCase = [&](const Stmt* st) -> bool {
            std::function<bool(const Stmt*, int)> ends = [&](const Stmt* x, int loopD) -> bool {
                if (!x) return false;
                if (isa<BreakStmt>(x)) return loopD == 0;
                if (isa<ReturnStmt>(x)) return true;
                if (isa<ContinueStmt>(x)) return true;
                if (auto* cs2 = dyn_cast<CompoundStmt>(x)) {
                    for (auto it2 = cs2->body_rbegin(); it2 != cs2->body_rend(); ++it2) {
                        if (isa<NullStmt>(*it2)) continue;
                        return ends(*it2, loopD);
                    }
                    return false;
                }
                if (auto* ifs = dyn_cast<IfStmt>(x)) {
                    if (!ifs->getElse()) return false;
                    return ends(ifs->getThen(), loopD) && ends(ifs->getElse(), loopD);
                }
                for (const Stmt* ch2 : x->children()) {
                    if (isa<WhileStmt>(ch2) || isa<ForStmt>(ch2) || isa<DoStmt>(ch2)) {
                        // loops absorb break; continue inside loop still terminates
                        // this statement path only through their own terminator.
                    }
                }
                return false;
            };
            return ends(st, 0);
        };
        bool allowed = true;
        for (size_t i = 0; i + 1 < groups.size(); ++i) {
            if (groups[i].body.empty() || !stmtEndsCase(groups[i].body.back())) {
                error(groups[i].labels.front()->getBeginLoc(),
                      "switch fallthrough is not supported by this Zincar translator version");
                allowed = false;
            }
        }
        if (!allowed) return;

        // Zincar requires default last and cannot put it inside a numeric
        // case list. If it shares a C group, emit that body's default arm
        // separately; the numeric aliases still use a single case list.
        const CaseGroup* defaultGroup = nullptr;
        auto emitBranchBody = [&](const CaseGroup& group) {
            ++switchDepth;
            for (const Stmt* st : group.body) emitStmt(st, depth + 2, out);
            --switchDepth;
            out << indent(depth + 1) << "}\n";
        };
        bool hasCase = false;
        out << ind << "switch (" << subj << ") {\n";
        for (const auto& group : groups) {
            std::string values;
            for (const SwitchCase* label : group.labels) {
                if (auto* cs = dyn_cast<CaseStmt>(label)) {
                    const Expr* lhs = cs->getLHS();
                    if (cs->getRHS()) {
                        error(cs->getBeginLoc(), "GNU switch case ranges are not supported");
                        continue;
                    }
                    long long xv = 0;
                    if (!tryEvalInt(lhs, xv)) {
                        error(lhs->getExprLoc(), "non-constant switch case expression is not supported");
                        continue;
                    }
                    if (!values.empty()) values += ", ";
                    values += emitBitPattern(static_cast<uint64_t>(xv));
                } else {
                    defaultGroup = &group;
                }
            }
            if (!values.empty()) {
                out << indent(depth + 1) << "case " << values << " {\n";
                emitBranchBody(group);
                hasCase = true;
            }
        }
        if (!hasCase) {
            error(ss->getBeginLoc(), "switch requires at least one numeric case for Zincar");
            return;
        }
        if (defaultGroup) {
            out << indent(depth + 1) << "default {\n";
            emitBranchBody(*defaultGroup);
        }
        out << ind << "}\n";
        return;
    }
    if (isa<BreakStmt>(s)) { out << ind << "break;\n"; return; }
    if (isa<ContinueStmt>(s)) {
        if (!loopStack.empty() && loopStack.back().hasInc && loopStack.back().inc) {
            std::ostringstream tmp;
            emitExprStatement(loopStack.back().inc, depth, tmp);
            out << tmp.str();
        }
        out << ind << "continue;\n";
        return;
    }
    if (isa<NullStmt>(s)) { return; }
    if (auto* gas = dyn_cast<GCCAsmStmt>(s)) {
        // Only an empty compiler barrier (xxHash's XXH_COMPILER_GUARD) is a
        // no-op. Anything else is rejected explicitly.
        std::string asmStr = gas->getAsmString() ? gas->getAsmString()->getString().str() : "";
        if (!asmStr.empty()) {
            error(gas->getBeginLoc(), "inline assembly is not supported by the Zincar translator");
            return;
        }
        for (unsigned i = 0; i < gas->getNumOutputs(); ++i) {
            const Expr* oe = gas->getOutputExpr(i);
            if (!oe || !isa<DeclRefExpr>(oe->IgnoreParenImpCasts())) {
                error(gas->getBeginLoc(), "non-trivial inline assembly operand is not supported");
                return;
            }
        }
        return;
    }
    if (auto* ls = dyn_cast<LabelStmt>(s)) {
        error(ls->getBeginLoc(), "goto/labels are not supported by the Zincar translator");
        return;
    }
    if (auto* gs = dyn_cast<GotoStmt>(s)) {
        error(gs->getBeginLoc(), "goto/labels are not supported by the Zincar translator");
        return;
    }
    if (auto* as = dyn_cast<AttributedStmt>(s)) {
        emitStmt(as->getSubStmt(), depth, out);
        return;
    }
    if (auto* se = dyn_cast<StmtExpr>(s)) {
        error(se->getBeginLoc(), "GNU statement expressions are not supported by the Zincar translator");
        return;
    }
    error(s->getBeginLoc(), std::string("unsupported statement: ") + s->getStmtClassName());
}

} // namespace ztr
