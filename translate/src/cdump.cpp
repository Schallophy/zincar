// zincar-cdump — thin Clang LibTooling frontend adapter.
//
// This program owns only C preprocessing, parsing, semantic analysis and
// deterministic emission of a versioned neutral dump (schema 1). Translation
// policy such as reachability, naming, diagnostics wording and source emission
// lives in the Zincar translator under translate/zcr/.
#include <clang/AST/ASTConsumer.h>
#include <clang/AST/ASTContext.h>
#include <clang/AST/Decl.h>
#include <clang/AST/Expr.h>
#include <clang/AST/RawCommentList.h>
#include <clang/AST/RecordLayout.h>
#include <clang/AST/RecursiveASTVisitor.h>
#include <clang/AST/Stmt.h>
#include <clang/AST/Type.h>
#include <clang/Frontend/CompilerInstance.h>
#include <clang/Frontend/FrontendAction.h>
#include <clang/Lex/Lexer.h>
#include <clang/Tooling/CompilationDatabase.h>
#include <clang/Tooling/Tooling.h>
#include <llvm/ADT/APFloat.h>
#include <llvm/ADT/APInt.h>
#include <llvm/Support/raw_ostream.h>

#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <tuple>
#include <vector>

#ifndef ZTR_VERSION
#define ZTR_VERSION "0.1.0"
#endif
#ifndef ZTR_CLANG_VERSION
#define ZTR_CLANG_VERSION "18.1.3"
#endif
#ifndef ZTR_RESOURCE_DIR
#define ZTR_RESOURCE_DIR ""
#endif
#ifndef ZTR_CLANG_EXE
#define ZTR_CLANG_EXE "clang"
#endif

using namespace clang;

namespace {

constexpr int SCHEMA = 1;

// Type kinds (documented in translate/zcr/README.md).
enum TypeKind {
    TK_VOID = 1, TK_INT = 2, TK_FLOAT = 3, TK_PTR = 4, TK_ARRAY = 5,
    TK_RECORD = 6, TK_FUNC = 7, TK_COMPLEX = 8, TK_ENUM = 9, TK_OTHER = 10
};

// Node kinds.
enum NodeKind {
    NK_COMPOUND = 1, NK_DECL = 2, NK_VAR = 3, NK_RETURN = 4, NK_IF = 5,
    NK_WHILE = 6, NK_DO = 7, NK_FOR = 8, NK_SWITCH = 9, NK_CASE = 10,
    NK_DEFAULT = 11, NK_BREAK = 12, NK_CONTINUE = 13, NK_NULL = 14,
    NK_LABEL = 15, NK_GOTO = 16, NK_ATTRIBUTED = 17, NK_ASM = 18,
    NK_STMT_EXPR = 19, NK_OTHER_STMT = 20,
    NK_PAREN = 30, NK_CONSTANT_EXPR = 31, NK_EXPR_CLEANUPS = 32,
    NK_FULL_EXPR = 33, NK_INT_LITERAL = 34, NK_CHAR_LITERAL = 35,
    NK_FLOAT_LITERAL = 36, NK_STRING_LITERAL = 37, NK_VAR_REF = 38,
    NK_FUNC_REF = 39, NK_ENUM_REF = 40, NK_DECL_REF_OTHER = 41,
    NK_UNARY = 42, NK_BINARY = 43, NK_CALL = 44, NK_CONDITIONAL = 45,
    NK_MEMBER = 46, NK_ARRAY_SUBSCRIPT = 47, NK_SIZEOF = 48,
    NK_INIT_LIST = 49, NK_IMPLICIT_VALUE_INIT = 50, NK_COMPOUND_LITERAL = 51,
    NK_CAST = 52, NK_NONE = 53, NK_OTHER_EXPR = 54
};

enum UnaryCode {
    UO_NEG = 1, UO_POS = 2, UO_NOT = 3, UO_LNOT = 4, UO_ADDR = 5,
    UO_DEREF = 6, UO_PREINC = 7, UO_PREDEC = 8, UO_POSTINC = 9,
    UO_POSTDEC = 10, UO_OTHER = 99
};

enum BinaryCode {
    OPB_ADD = 1, OPB_SUB = 2, OPB_MUL = 3, OPB_DIV = 4, OPB_REM = 5,
    OPB_AND = 6, OPB_OR = 7, OPB_XOR = 8, OPB_SHL = 9, OPB_SHR = 10,
    OPB_EQ = 11, OPB_NE = 12, OPB_LT = 13, OPB_LE = 14, OPB_GT = 15,
    OPB_GE = 16, OPB_LAND = 17, OPB_LOR = 18, OPB_COMMA = 19,
    OPB_ASSIGN = 20, OPB_ADD_ASSIGN = 21, OPB_SUB_ASSIGN = 22,
    OPB_MUL_ASSIGN = 23, OPB_DIV_ASSIGN = 24, OPB_REM_ASSIGN = 25,
    OPB_AND_ASSIGN = 26, OPB_OR_ASSIGN = 27, OPB_XOR_ASSIGN = 28,
    OPB_SHL_ASSIGN = 29, OPB_SHR_ASSIGN = 30, OPB_OTHER = 99
};

enum CastCode {
    CK_LVALUE_TO_RVALUE = 1, CK_TO_VOID = 2, CK_ARRAY_TO_POINTER_DECAY = 3,
    CK_FUNCTION_TO_POINTER_DECAY = 4, CK_BUILTIN_FN_TO_FN_PTR = 5,
    CK_NULL_TO_POINTER = 6, CK_BITCAST = 7, CK_ADDRESS_SPACE_CONVERSION = 8,
    CK_INTEGRAL_CAST = 9, CK_INTEGRAL_TO_POINTER = 10,
    CK_POINTER_TO_INTEGRAL = 11, CK_INTEGRAL_TO_BOOLEAN = 12,
    CK_FLOATING_TO_BOOLEAN = 13, CK_INTEGRAL_TO_FLOATING = 14,
    CK_FLOATING_TO_INTEGRAL = 15, CK_FLOATING_CAST = 16,
    CK_BOOLEAN_TO_SIGNED_INTEGRAL = 17, CK_POINTER_TO_BOOLEAN = 18,
    CK_NOOP = 19, CK_LVALUE_BITCAST = 20, CK_OTHER = 99
};

enum TraitCode { TR_SIZEOF = 1, TR_ALIGNOF = 2, TR_PREFERRED_ALIGNOF = 3, TR_OTHER = 99 };

// Node flags.
constexpr long long NF_SE = 1;
constexpr long long NF_EVAL = 2;
constexpr long long NF_CONST_INIT = 4;
constexpr long long NF_EXPLICIT_CAST = 8;

struct Loc {
    long long file = -1;
    long long line = 0;
    long long col = 0;
};

struct TypeRec {
    long long kind = 0, flags = 0, bits = 0, size = 0, align = 0;
    long long elem = 0, ref = -1, n = 0;
    std::string spell;
    FileID fid;
};

struct RecordRec {
    std::string name;
    long long file = -1, line = 0, col = 0;
    long long fstart = 0, fcount = 0, size = 0, flags = 0;
};

struct FieldRec {
    long long rec = 0;
    std::string name;
    long long type = 0, offset = 0, flags = 0;
    long long file = -1, line = 0, col = 0;
};

struct EnumRec {
    std::string name;
    long long file = -1, line = 0, col = 0;
    long long type = 0, cstart = 0, ccount = 0, flags = 0;
};

struct EnumConstRec {
    long long en = 0;
    std::string name;
    long long type = 0;
    uint64_t value = 0;
    long long file = -1, line = 0, col = 0;
};

struct TypedefRec {
    std::string name;
    long long type = 0, file = -1, line = 0, col = 0;
};

struct FuncRec {
    std::string name;
    long long ret = 0, file = -1, line = 0, col = 0, flags = 0;
    long long pstart = 0, pcount = 0, body = -1;
};

struct ParamRec {
    long long func = 0, var = -1;
    std::string name;
    long long type = 0, file = -1, line = 0, col = 0, flags = 0;
};

struct GlobalRec {
    std::string name;
    long long type = 0, file = -1, line = 0, col = 0, flags = 0;
    long long initkind = 0;
    uint64_t init = 0;
};

struct NodeRec {
    long long kind = 0, type = 0, file = -1, line = 0, col = 0;
    long long flags = 0;
    uint64_t eval = 0;
    long long a = -1, b = -1, c = -1, d = -1, e = 0, list = -1, next = -1;
    std::string s1, s2;
};

struct CommentRec {
    long long file = 0, start = 0, end = 0;
    std::string text;
};

std::string quote(const std::string& s) {
    std::string out = "\"";
    for (unsigned char c : s) {
        if (c == '\\') out += "\\\\";
        else if (c == '"') out += "\\\"";
        else if (c == '\n') out += "\\n";
        else if (c == '\r') out += "\\r";
        else if (c == '\t') out += "\\t";
        else if (c >= 32 && c < 127) out += static_cast<char>(c);
        else {
            char buf[8];
            std::snprintf(buf, sizeof(buf), "\\x%02x", c);
            out += buf;
        }
    }
    out += "\"";
    return out;
}

std::string hex64(uint64_t v) {
    char buf[32];
    std::snprintf(buf, sizeof(buf), "0x%016llx", static_cast<unsigned long long>(v));
    return buf;
}

bool isProjectName(llvm::StringRef name) {
    if (name.empty() || name[0] == '<') return false;
    if (name.starts_with("/usr/") && !name.contains("zincar")) return false;
    return true;
}

class FPFeatureVisitor : public RecursiveASTVisitor<FPFeatureVisitor> {
public:
    explicit FPFeatureVisitor(ASTContext& ctx) : Ctx(ctx) {}
    bool VisitExpr(Expr* e) {
        if (!e || Bad) return true;
        const LangOptions& lo = Ctx.getLangOpts();
        FPOptions baseline(lo);
        FPOptions actual = e->getFPFeaturesInEffect(lo);
        if (actual.getAsOpaqueInt() != baseline.getAsOpaqueInt()) Bad = true;
        return true;
    }
    bool Bad = false;
private:
    ASTContext& Ctx;
};

class Dumper {
public:
    Dumper(ASTContext& ctx) : Ctx(ctx), SM(ctx.getSourceManager()) {}

    std::string run(TranslationUnitDecl* tu) {
        typeId(Ctx.VoidTy);
        typeId(Ctx.BoolTy);
        typeId(Ctx.LongLongTy);
        collectDecls(tu);
        buildTables();
        emitFunctionBodies();
        collectComments();
        return serialize();
    }

private:
    ASTContext& Ctx;
    SourceManager& SM;
    std::vector<std::string> files;
    std::vector<FileID> fileIds;
    std::map<std::string, int> fileByName;

    std::vector<TypeRec> types;
    std::map<std::pair<const Type*, bool>, int> typeIds;

    std::vector<RecordRec> records;
    std::vector<FieldRec> fields;
    std::vector<EnumRec> enums;
    std::vector<EnumConstRec> enumConsts;
    std::vector<TypedefRec> typedefs;
    std::vector<FuncRec> funcs;
    std::vector<ParamRec> params;
    std::vector<GlobalRec> globals;
    std::vector<NodeRec> nodes;
    std::vector<CommentRec> comments;

    std::map<const RecordDecl*, int> recordIdByCanon;
    std::map<const FieldDecl*, int> fieldId;
    std::map<const EnumDecl*, int> enumIdByCanon;
    std::map<const EnumConstantDecl*, int> enumConstId;
    std::map<const FunctionDecl*, int> funcIdByCanon;
    std::map<const VarDecl*, int> globalIdByCanon;
    std::map<const VarDecl*, long long> varId;
    const FunctionDecl* curFunc = nullptr;
    long long nextVarId = 0;

    int fileId(const std::string& name, FileID fid) {
        auto it = fileByName.find(name);
        if (it != fileByName.end()) return it->second;
        int id = static_cast<int>(files.size());
        files.push_back(name);
        fileIds.push_back(fid);
        fileByName[name] = id;
        return id;
    }

    bool isProjectLoc(SourceLocation loc) const {
        if (loc.isInvalid()) return false;
        SourceLocation exp = SM.getExpansionLoc(loc);
        if (exp.isInvalid()) return false;
        if (SM.isInSystemHeader(exp)) return false;
        FileID fid = SM.getFileID(exp);
        if (fid.isInvalid()) return false;
        auto fe = SM.getFileEntryRefForID(fid);
        if (!fe) return false;
        return isProjectName(fe->getName());
    }

    Loc locOf(SourceLocation loc) {
        Loc l;
        if (loc.isInvalid()) return l;
        SourceLocation exp = SM.getExpansionLoc(loc);
        if (exp.isInvalid()) return l;
        PresumedLoc pl = SM.getPresumedLoc(exp);
        if (!pl.isValid()) return l;
        std::string fn = pl.getFilename() ? pl.getFilename() : "";
        l.file = fileId(fn, SM.getFileID(exp));
        l.line = pl.getLine();
        l.col = pl.getColumn();
        return l;
    }

    static std::tuple<std::string, unsigned, unsigned> sortKey(SourceManager& sm,
                                                              SourceLocation loc) {
        SourceLocation exp = sm.getExpansionLoc(loc);
        PresumedLoc pl = sm.getPresumedLoc(exp);
        return {pl.isValid() && pl.getFilename() ? pl.getFilename() : "",
                pl.isValid() ? pl.getLine() : 0, pl.isValid() ? pl.getColumn() : 0};
    }

    int typeId(QualType qt) {
        if (qt.isNull()) return 0;
        bool vol = qt.isVolatileQualified();
        const Type* ct = qt.getCanonicalType().getTypePtr();
        auto key = std::make_pair(ct, vol);
        auto found = typeIds.find(key);
        if (found != typeIds.end()) return found->second;
        QualType canon = qt.getCanonicalType();
        TypeRec tr;
        if (vol) tr.flags |= 1;
        tr.spell = canon.getAsString();
        if (canon->isAtomicType()) {
            tr.kind = TK_OTHER;
        } else if (canon->isVoidType()) {
            tr.kind = TK_VOID;
        } else if (canon->isBooleanType()) {
            tr.kind = TK_INT;
            tr.bits = 8;
            tr.flags |= 2 | 4;
        } else if (const EnumType* et = canon->getAs<EnumType>()) {
            tr.kind = TK_ENUM;
            const EnumDecl* ed = et->getDecl();
            QualType ut = ed ? ed->getIntegerType() : QualType();
            if (!ut.isNull()) {
                tr.bits = static_cast<long long>(Ctx.getTypeSize(ut));
                if (ut->isUnsignedIntegerType()) tr.flags |= 2;
            }
            const EnumDecl* canonEd = ed ? static_cast<const EnumDecl*>(ed->getCanonicalDecl()) : nullptr;
            auto it = enumIdByCanon.find(canonEd);
            tr.ref = it == enumIdByCanon.end() ? -1 : it->second;
        } else if (canon->isIntegerType()) {
            tr.kind = TK_INT;
            tr.bits = static_cast<long long>(Ctx.getTypeSize(canon));
            if (canon->isUnsignedIntegerType()) tr.flags |= 2;
        } else if (canon->isAnyComplexType()) {
            tr.kind = TK_COMPLEX;
        } else if (canon->isFloatingType()) {
            tr.kind = TK_FLOAT;
            if (const BuiltinType* bt = canon->getAs<BuiltinType>()) {
                if (bt->getKind() == BuiltinType::Float) tr.bits = 32;
                else if (bt->getKind() == BuiltinType::Double) tr.bits = 64;
            }
        } else if (const PointerType* pt = canon->getAs<PointerType>()) {
            tr.kind = TK_PTR;
            tr.elem = typeId(pt->getPointeeType());
        } else if (const ArrayType* at = canon->getAsArrayTypeUnsafe()) {
            tr.kind = TK_ARRAY;
            tr.elem = typeId(at->getElementType());
            if (const ConstantArrayType* cat = dyn_cast<ConstantArrayType>(at)) {
                llvm::APInt sz = cat->getSize();
                tr.n = sz.getZExtValue();
            } else {
                tr.flags |= 8; // incomplete or variable array
                tr.n = 0;
            }
        } else if (const RecordType* rt = canon->getAs<RecordType>()) {
            tr.kind = TK_RECORD;
            const RecordDecl* rd = rt->getDecl();
            const RecordDecl* canonRd = rd ? static_cast<const RecordDecl*>(rd->getCanonicalDecl()) : nullptr;
            auto it = recordIdByCanon.find(canonRd);
            tr.ref = it == recordIdByCanon.end() ? -1 : it->second;
        } else if (canon->isFunctionType() || canon->isFunctionProtoType()) {
            tr.kind = TK_FUNC;
            QualType rt = canon->castAs<FunctionType>()->getReturnType();
            tr.elem = typeId(rt);
        } else {
            tr.kind = TK_OTHER;
        }
        if (tr.kind == TK_INT || tr.kind == TK_ENUM || tr.kind == TK_FLOAT ||
            tr.kind == TK_PTR || tr.kind == TK_RECORD || tr.kind == TK_COMPLEX ||
            (tr.kind == TK_ARRAY && (tr.flags & 8) == 0)) {
            tr.size = static_cast<long long>(Ctx.getTypeSizeInChars(qt).getQuantity());
            tr.align = static_cast<long long>(Ctx.getTypeAlignInChars(qt).getQuantity());
        }
        int id = static_cast<int>(types.size());
        types.push_back(std::move(tr));
        typeIds[key] = id;
        return id;
    }

    void collectDecls(TranslationUnitDecl* tu) {
        std::map<const FunctionDecl*, std::pair<int, const FunctionDecl*>> funcMap;
        std::map<const RecordDecl*, std::pair<int, const RecordDecl*>> recMap;
        std::map<const EnumDecl*, std::pair<int, const EnumDecl*>> enMap;
        std::map<const VarDecl*, std::pair<int, const VarDecl*>> globMap;
        std::vector<std::pair<int, const TypedefDecl*>> tdList;
        int ord = 0;
        for (Decl* d : tu->decls()) {
            ++ord;
            if (auto* fd = dyn_cast<FunctionDecl>(d)) {
                if (!isProjectLoc(fd->getLocation())) continue;
                const FunctionDecl* canon = fd->getCanonicalDecl();
                auto it = funcMap.find(canon);
                bool hasBody = fd->doesThisDeclarationHaveABody();
                if (it == funcMap.end()) {
                    funcMap[canon] = {ord, fd};
                } else if (hasBody && !it->second.second->doesThisDeclarationHaveABody()) {
                    it->second = {ord, fd};
                }
            } else if (auto* rd = dyn_cast<RecordDecl>(d)) {
                if (!isProjectLoc(rd->getLocation())) continue;
                const RecordDecl* canon = static_cast<const RecordDecl*>(rd->getCanonicalDecl());
                auto it = recMap.find(canon);
                const RecordDecl* rep = rd->getDefinition() ? rd->getDefinition() : rd;
                if (it == recMap.end()) {
                    recMap[canon] = {ord, rep};
                } else if (rep->isCompleteDefinition() && !it->second.second->isCompleteDefinition()) {
                    it->second = {ord, rep};
                }
            } else if (auto* td = dyn_cast<TypedefDecl>(d)) {
                if (!isProjectLoc(td->getLocation())) continue;
                tdList.push_back({ord, td});
            } else if (auto* vd = dyn_cast<VarDecl>(d)) {
                if (vd->getDeclContext()->isTranslationUnit() &&
                    isProjectLoc(vd->getLocation())) {
                    const VarDecl* canon = vd->getCanonicalDecl();
                    auto it = globMap.find(canon);
                    if (it == globMap.end()) globMap[canon] = {ord, vd};
                    else if (vd->getInit() && !it->second.second->getInit()) it->second = {ord, vd};
                }
            }
        }
        // Enums need a separate loop because the map entry above is created only once.
        for (Decl* d : tu->decls()) {
            if (auto* ed = dyn_cast<EnumDecl>(d)) {
                if (!isProjectLoc(ed->getLocation())) continue;
                const EnumDecl* canon = static_cast<const EnumDecl*>(ed->getCanonicalDecl());
                auto it = enMap.find(canon);
                const EnumDecl* rep = ed->getDefinition() ? ed->getDefinition() : ed;
                if (it == enMap.end()) enMap[canon] = {0, rep};
                else if (rep->isCompleteDefinition() && !it->second.second->isCompleteDefinition())
                    it->second = {0, rep};
            }
        }

        struct FuncItem { int ord; const FunctionDecl* d; std::string name; };
        std::vector<FuncItem> fitems;
        for (auto& pr : funcMap) {
            const FunctionDecl* d = pr.second.second;
            fitems.push_back({pr.second.first, d, d->getNameAsString()});
        }
        std::sort(fitems.begin(), fitems.end(), [&](const FuncItem& a, const FuncItem& b) {
            auto ka = sortKey(SM, a.d->getLocation());
            auto kb = sortKey(SM, b.d->getLocation());
            if (ka != kb) return ka < kb;
            if (a.name != b.name) return a.name < b.name;
            return a.ord < b.ord;
        });
        for (size_t i = 0; i < fitems.size(); ++i)
            funcIdByCanon[fitems[i].d->getCanonicalDecl()] = static_cast<int>(i);
        funcDecls.clear();
        for (auto& it : fitems) funcDecls.push_back(it.d);

        struct RecItem { int ord; const RecordDecl* d; std::string name; };
        std::vector<RecItem> ritems;
        for (auto& pr : recMap) {
            const RecordDecl* d = pr.second.second;
            ritems.push_back({pr.second.first, d, d->getNameAsString()});
        }
        std::sort(ritems.begin(), ritems.end(), [&](const RecItem& a, const RecItem& b) {
            auto ka = sortKey(SM, a.d->getLocation());
            auto kb = sortKey(SM, b.d->getLocation());
            if (ka != kb) return ka < kb;
            if (a.name != b.name) return a.name < b.name;
            return a.ord < b.ord;
        });
        for (size_t i = 0; i < ritems.size(); ++i) {
            recordIdByCanon[static_cast<const RecordDecl*>(ritems[i].d->getCanonicalDecl())] = static_cast<int>(i);
            recordDecls.push_back(ritems[i].d);
        }

        struct EnumItem { const EnumDecl* d; std::string name; };
        std::vector<EnumItem> eitems;
        for (auto& pr : enMap) {
            const EnumDecl* d = pr.second.second;
            eitems.push_back({d, d->getNameAsString()});
        }
        std::sort(eitems.begin(), eitems.end(), [&](const EnumItem& a, const EnumItem& b) {
            auto ka = sortKey(SM, a.d->getLocation());
            auto kb = sortKey(SM, b.d->getLocation());
            if (ka != kb) return ka < kb;
            if (a.name != b.name) return a.name < b.name;
            return a.d < b.d;
        });
        for (size_t i = 0; i < eitems.size(); ++i) {
            enumIdByCanon[static_cast<const EnumDecl*>(eitems[i].d->getCanonicalDecl())] = static_cast<int>(i);
            enumDecls.push_back(eitems[i].d);
        }

        std::sort(tdList.begin(), tdList.end(), [&](const auto& a, const auto& b) {
            auto ka = sortKey(SM, a.second->getLocation());
            auto kb = sortKey(SM, b.second->getLocation());
            if (ka != kb) return ka < kb;
            std::string na = a.second->getNameAsString(), nb = b.second->getNameAsString();
            if (na != nb) return na < nb;
            return a.first < b.first;
        });
        for (auto& it : tdList) typedefDecls.push_back(it.second);

        struct GlobItem { int ord; const VarDecl* d; std::string name; };
        std::vector<GlobItem> gitems;
        for (auto& pr : globMap) {
            const VarDecl* d = pr.second.second;
            gitems.push_back({pr.second.first, d, d->getNameAsString()});
        }
        std::sort(gitems.begin(), gitems.end(), [&](const GlobItem& a, const GlobItem& b) {
            auto ka = sortKey(SM, a.d->getLocation());
            auto kb = sortKey(SM, b.d->getLocation());
            if (ka != kb) return ka < kb;
            if (a.name != b.name) return a.name < b.name;
            return a.ord < b.ord;
        });
        for (size_t i = 0; i < gitems.size(); ++i) {
            globalIdByCanon[gitems[i].d->getCanonicalDecl()] = static_cast<int>(i);
            globalDecls.push_back(gitems[i].d);
        }
    }

    void buildTables() {
        // Records and their fields.
        for (size_t rid = 0; rid < recordDecls.size(); ++rid) {
            const RecordDecl* rd = recordDecls[rid];
            RecordRec rr;
            rr.name = rd->getNameAsString();
            Loc l = locOf(rd->getLocation());
            rr.file = l.file; rr.line = l.line; rr.col = l.col;
            rr.fstart = static_cast<long long>(fields.size());
            rr.flags = 0;
            if (rd->isUnion()) rr.flags |= 1;
            bool complete = rd->isCompleteDefinition();
            if (complete) rr.flags |= 2;
            const ASTRecordLayout* layout = complete ? &Ctx.getASTRecordLayout(rd) : nullptr;
            if (layout) rr.size = static_cast<long long>(layout->getSize().getQuantity());
            unsigned fi = 0;
            for (const FieldDecl* fd : rd->fields()) {
                FieldRec fr;
                fr.rec = static_cast<long long>(rid);
                fr.name = fd->getNameAsString();
                fr.type = typeId(fd->getType());
                fr.flags = fd->isBitField() ? 1 : 0;
                if (layout) fr.offset = static_cast<long long>(layout->getFieldOffset(fd->getFieldIndex()) / 8);
                Loc fl = locOf(fd->getLocation());
                fr.file = fl.file; fr.line = fl.line; fr.col = fl.col;
                int fid = static_cast<int>(fields.size());
                fieldId[fd] = fid;
                fields.push_back(std::move(fr));
                ++fi;
            }
            rr.fcount = static_cast<long long>(fields.size()) - rr.fstart;
            records.push_back(std::move(rr));
        }
        // Enums and enumerators.
        for (size_t eid = 0; eid < enumDecls.size(); ++eid) {
            const EnumDecl* ed = enumDecls[eid];
            EnumRec er;
            er.name = ed->getNameAsString();
            Loc l = locOf(ed->getLocation());
            er.file = l.file; er.line = l.line; er.col = l.col;
            QualType et = QualType(ed->getTypeForDecl(), 0);
            er.type = typeId(et);
            er.flags = ed->isCompleteDefinition() ? 1 : 0;
            er.cstart = static_cast<long long>(enumConsts.size());
            long long bits = 0;
            bool isUnsigned = false;
            if (const EnumType* en = et->getAs<EnumType>()) {
                QualType ut = en->getDecl()->getIntegerType();
                if (!ut.isNull()) {
                    bits = static_cast<long long>(Ctx.getTypeSize(ut));
                    isUnsigned = ut->isUnsignedIntegerType();
                }
            }
            for (const EnumConstantDecl* ec : ed->enumerators()) {
                EnumConstRec cr;
                cr.en = static_cast<long long>(eid);
                cr.name = ec->getNameAsString();
                cr.type = typeId(ec->getType());
                llvm::APSInt val = ec->getInitVal();
                unsigned w = bits > 0 ? static_cast<unsigned>(bits) : 64u;
                llvm::APInt b = val.extOrTrunc(w);
                if (isUnsigned) {
                    cr.value = static_cast<uint64_t>(b.getZExtValue());
                } else {
                    llvm::APInt s = (w < 64) ? b.sext(64) : b;
                    cr.value = static_cast<uint64_t>(s.getZExtValue());
                }
                Loc cl = locOf(ec->getLocation());
                cr.file = cl.file; cr.line = cl.line; cr.col = cl.col;
                int cid = static_cast<int>(enumConsts.size());
                enumConstId[ec] = cid;
                enumConsts.push_back(std::move(cr));
            }
            er.ccount = static_cast<long long>(enumConsts.size()) - er.cstart;
            enums.push_back(std::move(er));
        }
        // Typedefs.
        for (const TypedefDecl* td : typedefDecls) {
            TypedefRec tr;
            tr.name = td->getNameAsString();
            tr.type = typeId(td->getUnderlyingType());
            Loc l = locOf(td->getLocation());
            tr.file = l.file; tr.line = l.line; tr.col = l.col;
            typedefs.push_back(std::move(tr));
        }
        // Functions and parameters.
        for (size_t fid = 0; fid < funcDecls.size(); ++fid) {
            const FunctionDecl* fd = funcDecls[fid];
            FuncRec fr;
            fr.name = fd->getNameAsString();
            fr.ret = typeId(fd->getReturnType());
            Loc l = locOf(fd->getLocation());
            fr.file = l.file; fr.line = l.line; fr.col = l.col;
            if (fd->doesThisDeclarationHaveABody()) fr.flags |= 1;
            if (fd->isVariadic()) fr.flags |= 2;
            if (fd->getStorageClass() == SC_Static) fr.flags |= 4;
            if (fd->hasAttr<StrictFPAttr>()) fr.flags |= 8;
            if (fd->doesThisDeclarationHaveABody()) {
                FPFeatureVisitor fpv(Ctx);
                fpv.TraverseStmt(fd->getBody());
                if (fpv.Bad) fr.flags |= 8;
            }
            fr.pstart = static_cast<long long>(params.size());
            for (const ParmVarDecl* pv : fd->parameters()) {
                ParamRec pr;
                pr.func = static_cast<long long>(fid);
                pr.name = pv->getNameAsString();
                pr.type = typeId(pv->getType());
                Loc pl = locOf(pv->getLocation());
                pr.file = pl.file; pr.line = pl.line; pr.col = pl.col;
                if (pv->getType().isVolatileQualified()) pr.flags |= 1;
                pr.var = -1;
                params.push_back(std::move(pr));
            }
            fr.pcount = static_cast<long long>(params.size()) - fr.pstart;
            funcs.push_back(std::move(fr));
        }
        // Assign stable parameter var ids for function definitions.
        for (size_t fid = 0; fid < funcDecls.size(); ++fid) {
            const FunctionDecl* fd = funcDecls[fid];
            if (!fd->doesThisDeclarationHaveABody()) continue;
            long long pidx = 0;
            for (const ParmVarDecl* pv : fd->parameters()) {
                if (static_cast<size_t>(fid) < funcs.size() &&
                    pidx < funcs[fid].pcount) {
                    params[funcs[fid].pstart + pidx].var = pidx;
                }
                varId[pv->getCanonicalDecl()] = pidx;
                varId[pv] = pidx;
                ++pidx;
            }
        }
        // Globals.
        for (const VarDecl* vd : globalDecls) {
            GlobalRec gr;
            gr.name = vd->getNameAsString();
            gr.type = typeId(vd->getType());
            Loc l = locOf(vd->getLocation());
            gr.file = l.file; gr.line = l.line; gr.col = l.col;
            if (vd->getStorageClass() == SC_Static) gr.flags |= 1;
            if (vd->getStorageClass() == SC_Extern) gr.flags |= 2;
            const Expr* init = vd->getInit();
            if (!init) {
                gr.initkind = 0;
            } else {
                long long v = 0;
                if (evalInt(init, v)) {
                    gr.initkind = 1;
                    gr.init = static_cast<uint64_t>(v);
                } else {
                    gr.initkind = 2;
                }
            }
            globals.push_back(std::move(gr));
        }
    }

    std::vector<const FunctionDecl*> funcDecls;
    std::vector<const RecordDecl*> recordDecls;
    std::vector<const EnumDecl*> enumDecls;
    std::vector<const TypedefDecl*> typedefDecls;
    std::vector<const VarDecl*> globalDecls;

    bool evalInt(const Expr* e, long long& out) const {
        if (!e) return false;
        if (e->getType()->isFloatingType() || e->getType()->isAnyComplexType()) return false;
        Expr::EvalResult er;
        if (!const_cast<Expr*>(e)->EvaluateAsInt(er, Ctx)) return false;
        if (!er.Val.isInt()) return false;
        llvm::APSInt res = er.Val.getInt();
        if (res.getBitWidth() > 64 && res.getActiveBits() > 64) return false;
        if (res.isSigned()) out = res.getSExtValue();
        else out = static_cast<long long>(res.getZExtValue());
        return true;
    }

    void setExprCommon(NodeRec& n, const Expr* e) {
        n.type = typeId(e->getType());
        Loc l = locOf(e->getExprLoc());
        n.file = l.file; n.line = l.line; n.col = l.col;
        if (const_cast<Expr*>(e)->HasSideEffects(Ctx, true)) n.flags |= NF_SE;
        long long v = 0;
        if (evalInt(e, v)) {
            n.flags |= NF_EVAL;
            n.eval = static_cast<uint64_t>(v);
        }
    }

    NodeRec stmtBase(int kind, const Stmt* s) {
        NodeRec n;
        n.kind = kind;
        n.type = 0;
        Loc l = locOf(s->getBeginLoc());
        n.file = l.file; n.line = l.line; n.col = l.col;
        return n;
    }

    long long addNode(NodeRec&& n) {
        long long id = static_cast<long long>(nodes.size());
        nodes.push_back(std::move(n));
        return id;
    }

    long long emitNone() {
        NodeRec n;
        n.kind = NK_NONE;
        n.type = 0;
        return addNode(std::move(n));
    }

    int unaryCode(UnaryOperatorKind op) {
        switch (op) {
            case UO_Minus: return UO_NEG;
            case UO_Plus: return UO_POS;
            case UO_Not: return UO_NOT;
            case UO_LNot: return UO_LNOT;
            case UO_AddrOf: return UO_ADDR;
            case UO_Deref: return UO_DEREF;
            case UO_PreInc: return UO_PREINC;
            case UO_PreDec: return UO_PREDEC;
            case UO_PostInc: return UO_POSTINC;
            case UO_PostDec: return UO_POSTDEC;
            default: return UO_OTHER;
        }
    }

    int binaryCode(BinaryOperatorKind op) {
        switch (op) {
            case BO_Add: return OPB_ADD;
            case BO_Sub: return OPB_SUB;
            case BO_Mul: return OPB_MUL;
            case BO_Div: return OPB_DIV;
            case BO_Rem: return OPB_REM;
            case BO_And: return OPB_AND;
            case BO_Or: return OPB_OR;
            case BO_Xor: return OPB_XOR;
            case BO_Shl: return OPB_SHL;
            case BO_Shr: return OPB_SHR;
            case BO_EQ: return OPB_EQ;
            case BO_NE: return OPB_NE;
            case BO_LT: return OPB_LT;
            case BO_LE: return OPB_LE;
            case BO_GT: return OPB_GT;
            case BO_GE: return OPB_GE;
            case BO_LAnd: return OPB_LAND;
            case BO_LOr: return OPB_LOR;
            case BO_Comma: return OPB_COMMA;
            case BO_Assign: return OPB_ASSIGN;
            case BO_AddAssign: return OPB_ADD_ASSIGN;
            case BO_SubAssign: return OPB_SUB_ASSIGN;
            case BO_MulAssign: return OPB_MUL_ASSIGN;
            case BO_DivAssign: return OPB_DIV_ASSIGN;
            case BO_RemAssign: return OPB_REM_ASSIGN;
            case BO_AndAssign: return OPB_AND_ASSIGN;
            case BO_OrAssign: return OPB_OR_ASSIGN;
            case BO_XorAssign: return OPB_XOR_ASSIGN;
            case BO_ShlAssign: return OPB_SHL_ASSIGN;
            case BO_ShrAssign: return OPB_SHR_ASSIGN;
            default: return OPB_OTHER;
        }
    }

    int castCode(CastKind k) {
        switch (k) {
            case CK_LValueToRValue: return CK_LVALUE_TO_RVALUE;
            case CK_ToVoid: return CK_TO_VOID;
            case CK_ArrayToPointerDecay: return CK_ARRAY_TO_POINTER_DECAY;
            case CK_FunctionToPointerDecay: return CK_FUNCTION_TO_POINTER_DECAY;
            case CK_BuiltinFnToFnPtr: return CK_BUILTIN_FN_TO_FN_PTR;
            case CK_NullToPointer: return CK_NULL_TO_POINTER;
            case CK_BitCast: return CK_BITCAST;
            case CK_AddressSpaceConversion: return CK_ADDRESS_SPACE_CONVERSION;
            case CK_IntegralCast: return CK_INTEGRAL_CAST;
            case CK_IntegralToPointer: return CK_INTEGRAL_TO_POINTER;
            case CK_PointerToIntegral: return CK_POINTER_TO_INTEGRAL;
            case CK_IntegralToBoolean: return CK_INTEGRAL_TO_BOOLEAN;
            case CK_FloatingToBoolean: return CK_FLOATING_TO_BOOLEAN;
            case CK_IntegralToFloating: return CK_INTEGRAL_TO_FLOATING;
            case CK_FloatingToIntegral: return CK_FLOATING_TO_INTEGRAL;
            case CK_FloatingCast: return CK_FLOATING_CAST;
            case CK_BooleanToSignedIntegral: return CK_BOOLEAN_TO_SIGNED_INTEGRAL;
            case CK_PointerToBoolean: return CK_POINTER_TO_BOOLEAN;
            case CK_NoOp: return CK_NOOP;
            case CK_LValueBitCast: return CK_LVALUE_BITCAST;
            default: return CK_OTHER;
        }
    }

    long long emitStmtList(const Stmt* const* list, unsigned n) {
        long long first = -1, prev = -1;
        for (unsigned i = 0; i < n; ++i) {
            if (!list[i]) continue;
            long long id = emitStmt(list[i]);
            if (first < 0) first = id;
            if (prev >= 0) nodes[prev].next = id;
            prev = id;
        }
        return first;
    }

    long long emitExprList(const Expr* const* list, unsigned n) {
        long long first = -1, prev = -1;
        for (unsigned i = 0; i < n; ++i) {
            if (!list[i]) continue;
            long long id = emitExpr(list[i]);
            if (first < 0) first = id;
            if (prev >= 0) nodes[prev].next = id;
            prev = id;
        }
        return first;
    }

    long long emitStmt(const Stmt* s) {
        if (!s) return -1;
        if (auto* cs = dyn_cast<CompoundStmt>(s)) {
            NodeRec n = stmtBase(NK_COMPOUND, s);
            std::vector<const Stmt*> kids(cs->body_begin(), cs->body_end());
            n.list = emitStmtList(kids.data(), static_cast<unsigned>(kids.size()));
            return addNode(std::move(n));
        }
        if (auto* ds = dyn_cast<DeclStmt>(s)) {
            NodeRec n = stmtBase(NK_DECL, s);
            long long first = -1, prev = -1;
            for (const Decl* d : ds->decls()) {
                if (auto* vd = dyn_cast<VarDecl>(d)) {
                    long long id = emitVarDecl(vd);
                    if (first < 0) first = id;
                    if (prev >= 0) nodes[prev].next = id;
                    prev = id;
                }
            }
            n.list = first;
            return addNode(std::move(n));
        }
        if (auto* rs = dyn_cast<ReturnStmt>(s)) {
            NodeRec n = stmtBase(NK_RETURN, s);
            if (rs->getRetValue()) n.a = emitExpr(rs->getRetValue());
            return addNode(std::move(n));
        }
        if (auto* is = dyn_cast<IfStmt>(s)) {
            NodeRec n = stmtBase(NK_IF, s);
            n.a = emitExpr(is->getCond());
            n.b = emitStmt(is->getThen());
            n.c = is->getElse() ? emitStmt(is->getElse()) : -1;
            return addNode(std::move(n));
        }
        if (auto* ws = dyn_cast<WhileStmt>(s)) {
            NodeRec n = stmtBase(NK_WHILE, s);
            n.a = emitExpr(ws->getCond());
            n.b = emitStmt(ws->getBody());
            return addNode(std::move(n));
        }
        if (auto* ds = dyn_cast<DoStmt>(s)) {
            NodeRec n = stmtBase(NK_DO, s);
            n.a = emitStmt(ds->getBody());
            n.b = emitExpr(ds->getCond());
            return addNode(std::move(n));
        }
        if (auto* fs = dyn_cast<ForStmt>(s)) {
            NodeRec n = stmtBase(NK_FOR, s);
            n.a = fs->getInit() ? emitStmt(fs->getInit()) : -1;
            n.b = fs->getCond() ? emitExpr(fs->getCond()) : -1;
            n.c = fs->getInc() ? emitExpr(fs->getInc()) : -1;
            n.d = emitStmt(fs->getBody());
            return addNode(std::move(n));
        }
        if (auto* ss = dyn_cast<SwitchStmt>(s)) {
            NodeRec n = stmtBase(NK_SWITCH, s);
            n.a = emitExpr(ss->getCond());
            n.b = emitStmt(ss->getBody());
            return addNode(std::move(n));
        }
        if (auto* cs = dyn_cast<CaseStmt>(s)) {
            NodeRec n = stmtBase(NK_CASE, s);
            n.a = emitExpr(cs->getLHS());
            n.b = cs->getRHS() ? emitExpr(cs->getRHS()) : -1;
            n.c = cs->getSubStmt() ? emitStmt(cs->getSubStmt()) : -1;
            return addNode(std::move(n));
        }
        if (auto* ds = dyn_cast<DefaultStmt>(s)) {
            NodeRec n = stmtBase(NK_DEFAULT, s);
            n.c = ds->getSubStmt() ? emitStmt(ds->getSubStmt()) : -1;
            return addNode(std::move(n));
        }
        if (isa<BreakStmt>(s)) return addNode(stmtBase(NK_BREAK, s));
        if (isa<ContinueStmt>(s)) return addNode(stmtBase(NK_CONTINUE, s));
        if (isa<NullStmt>(s)) return addNode(stmtBase(NK_NULL, s));
        if (auto* ls = dyn_cast<LabelStmt>(s)) {
            NodeRec n = stmtBase(NK_LABEL, s);
            n.s1 = ls->getName();
            n.a = emitStmt(ls->getSubStmt());
            return addNode(std::move(n));
        }
        if (auto* gs = dyn_cast<GotoStmt>(s)) {
            NodeRec n = stmtBase(NK_GOTO, s);
            n.s1 = gs->getLabel() ? gs->getLabel()->getName() : "";
            return addNode(std::move(n));
        }
        if (auto* as = dyn_cast<AttributedStmt>(s)) {
            NodeRec n = stmtBase(NK_ATTRIBUTED, s);
            n.a = emitStmt(as->getSubStmt());
            return addNode(std::move(n));
        }
        if (auto* gas = dyn_cast<GCCAsmStmt>(s)) {
            NodeRec n = stmtBase(NK_ASM, s);
            n.s1 = gas->getAsmString() ? gas->getAsmString()->getString().str() : "";
            std::vector<const Expr*> outs;
            for (unsigned i = 0; i < gas->getNumOutputs(); ++i)
                if (const Expr* oe = gas->getOutputExpr(i)) outs.push_back(oe);
            n.list = emitExprList(outs.data(), static_cast<unsigned>(outs.size()));
            return addNode(std::move(n));
        }
        if (isa<StmtExpr>(s)) {
            // StmtExpr derives from Expr; emitExpr handles it below.
            return emitExpr(cast<Expr>(s));
        }
        if (auto* e = dyn_cast<Expr>(s)) return emitExpr(e);
        NodeRec n = stmtBase(NK_OTHER_STMT, s);
        n.s1 = s->getStmtClassName();
        return addNode(std::move(n));
    }

    long long emitVarDecl(const VarDecl* vd) {
        NodeRec n;
        n.kind = NK_VAR;
        n.type = typeId(vd->getType());
        Loc l = locOf(vd->getLocation());
        n.file = l.file; n.line = l.line; n.col = l.col;
        n.s1 = vd->getNameAsString();
        const VarDecl* canon = vd->getCanonicalDecl();
        auto it = varId.find(canon);
        long long vid;
        if (it == varId.end()) {
            vid = nextVarId++;
            varId[canon] = vid;
            varId[vd] = vid;
        } else {
            vid = it->second;
            varId[vd] = vid;
        }
        n.b = vid;
        if (vd->getStorageClass() == SC_Static) n.flags |= 8;
        if (vd->getStorageClass() == SC_Extern) n.flags |= 16;
        if (vd->getInit()) n.a = emitExpr(vd->getInit());
        return addNode(std::move(n));
    }

    long long emitExpr(const Expr* e) {
        if (!e) return -1;
        if (auto* se = dyn_cast<StmtExpr>(e)) {
            NodeRec n;
            n.kind = NK_STMT_EXPR;
            setExprCommon(n, e);
            n.a = emitStmt(se->getSubStmt());
            return addNode(std::move(n));
        }
        if (auto* pe = dyn_cast<ParenExpr>(e)) {
            NodeRec n;
            n.kind = NK_PAREN;
            setExprCommon(n, e);
            n.a = emitExpr(pe->getSubExpr());
            return addNode(std::move(n));
        }
        if (auto* ce = dyn_cast<ConstantExpr>(e)) {
            NodeRec n;
            n.kind = NK_CONSTANT_EXPR;
            setExprCommon(n, e);
            n.a = emitExpr(ce->getSubExpr());
            return addNode(std::move(n));
        }
        if (auto* ew = dyn_cast<ExprWithCleanups>(e)) {
            NodeRec n;
            n.kind = NK_EXPR_CLEANUPS;
            setExprCommon(n, e);
            n.a = emitExpr(ew->getSubExpr());
            return addNode(std::move(n));
        }
        if (auto* fu = dyn_cast<FullExpr>(e)) {
            NodeRec n;
            n.kind = NK_FULL_EXPR;
            setExprCommon(n, e);
            n.a = emitExpr(fu->getSubExpr());
            return addNode(std::move(n));
        }
        if (auto* il = dyn_cast<IntegerLiteral>(e)) {
            NodeRec n;
            n.kind = NK_INT_LITERAL;
            setExprCommon(n, il);
            n.a = static_cast<long long>(il->getValue().getZExtValue());
            bool invalid = false;
            llvm::StringRef text = Lexer::getSourceText(
                CharSourceRange::getTokenRange(il->getSourceRange()), SM,
                Ctx.getLangOpts(), &invalid);
            if (!invalid && !text.empty()) n.s1 = text.str();
            return addNode(std::move(n));
        }
        if (auto* cl = dyn_cast<CharacterLiteral>(e)) {
            NodeRec n;
            n.kind = NK_CHAR_LITERAL;
            setExprCommon(n, cl);
            n.a = cl->getValue();
            return addNode(std::move(n));
        }
        if (auto* fl = dyn_cast<FloatingLiteral>(e)) {
            NodeRec n;
            n.kind = NK_FLOAT_LITERAL;
            setExprCommon(n, fl);
            llvm::APFloat ap = fl->getValue();
            llvm::APInt bits = ap.bitcastToAPInt();
            uint64_t raw = 0;
            if (bits.getBitWidth() <= 64) raw = bits.getZExtValue();
            if (bits.getBitWidth() == 32) raw &= 0xffffffffULL;
            n.a = static_cast<long long>(raw);
            return addNode(std::move(n));
        }
        if (auto* sl = dyn_cast<StringLiteral>(e)) {
            NodeRec n;
            n.kind = NK_STRING_LITERAL;
            setExprCommon(n, sl);
            n.s1 = sl->getBytes().str();
            return addNode(std::move(n));
        }
        if (auto* dr = dyn_cast<DeclRefExpr>(e)) {
            NodeRec n;
            setExprCommon(n, dr);
            if (auto* vd = dyn_cast<VarDecl>(dr->getDecl())) {
                n.kind = NK_VAR_REF;
                n.s1 = vd->getNameAsString();
                n.type = typeId(vd->getType());
                if (vd->getDeclContext()->isTranslationUnit()) {
                    n.b = 1;
                    auto it = globalIdByCanon.find(vd->getCanonicalDecl());
                    n.a = it == globalIdByCanon.end() ? -1 : it->second;
                } else {
                    n.b = 0;
                    auto it = varId.find(vd->getCanonicalDecl());
                    if (it == varId.end()) {
                        auto it2 = varId.find(vd);
                        if (it2 != varId.end()) it = it2;
                    }
                    n.a = it == varId.end() ? -1 : it->second;
                }
            } else if (auto* fd = dyn_cast<FunctionDecl>(dr->getDecl())) {
                n.kind = NK_FUNC_REF;
                n.s1 = fd->getNameAsString();
                auto it = funcIdByCanon.find(fd->getCanonicalDecl());
                n.a = it == funcIdByCanon.end() ? -1 : it->second;
            } else if (auto* ec = dyn_cast<EnumConstantDecl>(dr->getDecl())) {
                n.kind = NK_ENUM_REF;
                n.s1 = ec->getNameAsString();
                auto it = enumConstId.find(ec);
                n.b = it == enumConstId.end() ? -1 : it->second;
                const EnumDecl* ed = dyn_cast<EnumDecl>(ec->getDeclContext());
                if (ed) {
                    auto eit = enumIdByCanon.find(static_cast<const EnumDecl*>(ed->getCanonicalDecl()));
                    n.a = eit == enumIdByCanon.end() ? -1 : eit->second;
                    n.type = typeId(QualType(ed->getTypeForDecl(), 0));
                } else {
                    n.a = -1;
                    n.type = typeId(ec->getType());
                }
            } else {
                n.kind = NK_DECL_REF_OTHER;
                n.s1 = dr->getDecl() && dr->getDecl()->getDeclName()
                    ? dr->getDecl()->getNameAsString() : "";
            }
            return addNode(std::move(n));
        }
        if (auto* uo = dyn_cast<UnaryOperator>(e)) {
            NodeRec n;
            n.kind = NK_UNARY;
            setExprCommon(n, uo);
            n.e = unaryCode(uo->getOpcode());
            if (n.e == UO_OTHER)
                n.s1 = UnaryOperator::getOpcodeStr(uo->getOpcode()).str();
            n.a = emitExpr(uo->getSubExpr());
            return addNode(std::move(n));
        }
        if (auto* bo = dyn_cast<BinaryOperator>(e)) {
            NodeRec n;
            n.kind = NK_BINARY;
            setExprCommon(n, bo);
            n.e = binaryCode(bo->getOpcode());
            if (n.e == OPB_OTHER) n.s1 = BinaryOperator::getOpcodeStr(bo->getOpcode()).str();
            n.a = emitExpr(bo->getLHS());
            n.b = emitExpr(bo->getRHS());
            if (auto* ca = dyn_cast<CompoundAssignOperator>(bo)) {
                n.c = typeId(ca->getComputationLHSType());
                n.d = typeId(ca->getComputationResultType());
            }
            return addNode(std::move(n));
        }
        if (auto* ce = dyn_cast<CallExpr>(e)) {
            NodeRec n;
            n.kind = NK_CALL;
            setExprCommon(n, ce);
            n.a = emitExpr(ce->getCallee());
            std::vector<const Expr*> args;
            for (unsigned i = 0; i < ce->getNumArgs(); ++i) args.push_back(ce->getArg(i));
            long long first = -1, prev = -1;
            long long firstArgId = -1;
            for (const Expr* arg : args) {
                long long id = emitExpr(arg);
                if (firstArgId < 0) firstArgId = id;
                if (first < 0) first = id;
                if (prev >= 0) nodes[prev].next = id;
                prev = id;
            }
            n.list = first;
            const FunctionDecl* callee = ce->getDirectCallee();
            if (callee && callee->getName() == "__builtin_constant_p" &&
                ce->getNumArgs() > 0 && firstArgId >= 0) {
                if (ce->getArg(0)->isConstantInitializer(Ctx, false))
                    nodes[firstArgId].flags |= NF_CONST_INIT;
            }
            return addNode(std::move(n));
        }
        if (auto* co = dyn_cast<ConditionalOperator>(e)) {
            NodeRec n;
            n.kind = NK_CONDITIONAL;
            setExprCommon(n, co);
            n.a = emitExpr(co->getCond());
            n.b = emitExpr(co->getTrueExpr());
            n.c = emitExpr(co->getFalseExpr());
            return addNode(std::move(n));
        }
        if (auto* me = dyn_cast<MemberExpr>(e)) {
            NodeRec n;
            n.kind = NK_MEMBER;
            setExprCommon(n, me);
            n.a = emitExpr(me->getBase());
            n.e = me->isArrow() ? 1 : 0;
            if (auto* fd = dyn_cast<FieldDecl>(me->getMemberDecl())) {
                n.s1 = fd->getNameAsString();
                auto it = fieldId.find(fd);
                n.b = it == fieldId.end() ? -1 : it->second;
            } else if (me->getMemberDecl()) {
                n.s1 = me->getMemberDecl()->getNameAsString();
            }
            return addNode(std::move(n));
        }
        if (auto* ase = dyn_cast<ArraySubscriptExpr>(e)) {
            NodeRec n;
            n.kind = NK_ARRAY_SUBSCRIPT;
            setExprCommon(n, ase);
            n.a = emitExpr(ase->getBase());
            n.b = emitExpr(ase->getIdx());
            return addNode(std::move(n));
        }
        if (auto* uett = dyn_cast<UnaryExprOrTypeTraitExpr>(e)) {
            NodeRec n;
            n.kind = NK_SIZEOF;
            setExprCommon(n, uett);
            UnaryExprOrTypeTrait tk = uett->getKind();
            if (tk == UETT_SizeOf) n.e = TR_SIZEOF;
            else if (tk == UETT_AlignOf) n.e = TR_ALIGNOF;
            else if (tk == UETT_PreferredAlignOf) n.e = TR_PREFERRED_ALIGNOF;
            else { n.e = TR_OTHER; n.s1 = clang::getTraitName(tk); }
            QualType at = uett->isArgumentType() ? uett->getArgumentType()
                                                 : uett->getArgumentExpr()->getType();
            n.a = typeId(at);
            if (!(n.flags & NF_EVAL) && !at.isNull()) {
                long long v = 0;
                bool ok = false;
                if (!at->isAnyComplexType() && !at->isVariableArrayType() &&
                    !at->isIncompleteType()) {
                    if (tk == UETT_SizeOf) {
                        if (at->isConstantSizeType()) {
                            v = static_cast<long long>(Ctx.getTypeSizeInChars(at).getQuantity());
                            ok = true;
                        }
                    } else if (tk == UETT_AlignOf || tk == UETT_PreferredAlignOf) {
                        v = static_cast<long long>(Ctx.getTypeAlignInChars(at).getQuantity());
                        ok = true;
                    }
                }
                if (ok) {
                    n.flags |= NF_EVAL;
                    n.eval = static_cast<uint64_t>(v);
                }
            }
            return addNode(std::move(n));
        }
        if (auto* ile = dyn_cast<InitListExpr>(e)) {
            const InitListExpr* use = ile;
            if (!use->isSemanticForm()) {
                if (const InitListExpr* sem = use->getSemanticForm()) use = sem;
            }
            NodeRec n;
            n.kind = NK_INIT_LIST;
            setExprCommon(n, e);
            long long first = -1, prev = -1;
            for (unsigned i = 0; i < use->getNumInits(); ++i) {
                const Expr* ie = use->getInit(i);
                long long id;
                if (!ie) id = emitNone();
                else if (isa<ImplicitValueInitExpr>(ie)) {
                    NodeRec iv;
                    iv.kind = NK_IMPLICIT_VALUE_INIT;
                    setExprCommon(iv, ie);
                    id = addNode(std::move(iv));
                } else id = emitExpr(ie);
                if (first < 0) first = id;
                if (prev >= 0) nodes[prev].next = id;
                prev = id;
            }
            n.list = first;
            n.e = use->getNumInits();
            return addNode(std::move(n));
        }
        if (auto* ive = dyn_cast<ImplicitValueInitExpr>(e)) {
            NodeRec n;
            n.kind = NK_IMPLICIT_VALUE_INIT;
            setExprCommon(n, ive);
            return addNode(std::move(n));
        }
        if (auto* cl = dyn_cast<CompoundLiteralExpr>(e)) {
            NodeRec n;
            n.kind = NK_COMPOUND_LITERAL;
            setExprCommon(n, cl);
            n.a = emitExpr(cl->getInitializer());
            return addNode(std::move(n));
        }
        if (auto* cast = dyn_cast<CastExpr>(e)) {
            NodeRec n;
            n.kind = NK_CAST;
            setExprCommon(n, cast);
            int ck = castCode(cast->getCastKind());
            n.e = ck;
            if (ck == CK_OTHER) n.s1 = cast->getCastKindName();
            if (isa<ExplicitCastExpr>(cast)) n.flags |= NF_EXPLICIT_CAST;
            n.a = emitExpr(cast->getSubExpr());
            return addNode(std::move(n));
        }
        NodeRec n;
        n.kind = NK_OTHER_EXPR;
        setExprCommon(n, e);
        n.s1 = e->getStmtClassName();
        return addNode(std::move(n));
    }

    void emitFunctionBodies() {
        for (size_t fid = 0; fid < funcDecls.size(); ++fid) {
            const FunctionDecl* fd = funcDecls[fid];
            if (!fd->doesThisDeclarationHaveABody() || fid >= funcs.size()) continue;
            curFunc = fd;
            varId.clear();
            nextVarId = 0;
            long long pidx = 0;
            for (const ParmVarDecl* pv : fd->parameters()) {
                varId[pv->getCanonicalDecl()] = pidx;
                varId[pv] = pidx;
                ++pidx;
            }
            nextVarId = pidx;
            funcs[fid].body = emitStmt(fd->getBody());
            curFunc = nullptr;
        }
    }

    void collectComments() {
        for (size_t fi = 0; fi < files.size(); ++fi) {
            if (fi >= fileIds.size()) break;
            FileID fid = fileIds[fi];
            if (fid.isInvalid() || !isProjectName(files[fi])) continue;
            llvm::MemoryBufferRef buf = SM.getBufferOrFake(fid);
            const char* data = buf.getBufferStart();
            size_t n = buf.getBufferSize();
            auto lineLeading = [&](size_t at) {
                for (size_t p = at; p > 0; --p) {
                    char ch = data[p - 1];
                    if (ch == '\n' || ch == '\r') break;
                    if (ch != ' ' && ch != '\t') return false;
                }
                return true;
            };
            auto lineEndClean = [&](size_t at) {
                for (size_t p = at; p < n; ++p) {
                    char ch = data[p];
                    if (ch == '\n' || ch == '\r') break;
                    if (ch != ' ' && ch != '\t') return false;
                }
                return true;
            };
            size_t i = 0;
            long long line = 1;
            while (i < n) {
                char c = data[i];
                if (c == '\n') { line += 1; i += 1; continue; }
                if (c == '"' || c == '\'') {
                    char q = c;
                    i += 1;
                    while (i < n) {
                        if (data[i] == '\\' && i + 1 < n) {
                            if (data[i + 1] == '\n') line += 1;
                            i += 2;
                            continue;
                        }
                        if (data[i] == q) { i += 1; break; }
                        if (data[i] == '\n') line += 1;
                        i += 1;
                    }
                    continue;
                }
                if (c == '/' && i + 1 < n && data[i + 1] == '/') {
                    size_t st = i;
                    long long sl = line;
                    while (i < n && data[i] != '\n') i += 1;
                    if (lineLeading(st) && lineEndClean(i)) {
                        CommentRec cr;
                        cr.file = static_cast<long long>(fi);
                        cr.start = sl;
                        cr.end = sl;
                        cr.text.assign(data + st, i - st);
                        comments.push_back(std::move(cr));
                    }
                    continue;
                }
                if (c == '/' && i + 1 < n && data[i + 1] == '*') {
                    size_t st = i;
                    long long sl = line;
                    i += 2;
                    while (i + 1 < n && !(data[i] == '*' && data[i + 1] == '/')) {
                        if (data[i] == '\n') line += 1;
                        i += 1;
                    }
                    if (i + 1 < n) i += 2;
                    else i = n;
                    long long el = line;
                    if (lineLeading(st) && lineEndClean(i)) {
                        CommentRec cr;
                        cr.file = static_cast<long long>(fi);
                        cr.start = sl;
                        cr.end = el;
                        cr.text.assign(data + st, i - st);
                        comments.push_back(std::move(cr));
                    }
                    continue;
                }
                i += 1;
            }
        }
        std::sort(comments.begin(), comments.end(), [](const CommentRec& a, const CommentRec& b) {
            if (a.file != b.file) return a.file < b.file;
            if (a.start != b.start) return a.start < b.start;
            if (a.end != b.end) return a.end < b.end;
            return a.text < b.text;
        });
    }

    std::string serialize() {
        std::ostringstream out;
        out << "ztrdump " << SCHEMA << "\n";
        out << "producer " << quote(std::string("zincar-cdump ") + ZTR_VERSION) << "\n";
        out << "clang " << quote(ZTR_CLANG_VERSION) << "\n";
        out << "target " << quote(Ctx.getTargetInfo().getTriple().str()) << "\n";
        out << "endian " << (Ctx.getTargetInfo().isLittleEndian() ? 1 : 0) << "\n";
        out << "pointer_bytes " << Ctx.getTargetInfo().getPointerWidth(LangAS::Default) / 8 << "\n";
        out << "char_signed "
            << (Ctx.CharTy->isSignedIntegerType() ? 1 : 0) << "\n";
        out << "counts " << files.size() << " " << types.size() << " "
            << records.size() << " " << fields.size() << " " << enums.size() << " "
            << enumConsts.size() << " " << typedefs.size() << " " << funcs.size() << " "
            << params.size() << " " << globals.size() << " " << nodes.size() << " "
            << comments.size() << "\n";
        for (size_t i = 0; i < files.size(); ++i)
            out << "file " << i << " " << quote(files[i]) << "\n";
        for (size_t i = 0; i < types.size(); ++i) {
            const TypeRec& t = types[i];
            out << "type " << i << " " << t.kind << " " << t.flags << " " << t.bits
                << " " << t.size << " " << t.align << " " << t.elem << " " << t.ref
                << " " << t.n << " " << quote(t.spell) << "\n";
        }
        for (size_t i = 0; i < records.size(); ++i) {
            const RecordRec& r = records[i];
            out << "record " << i << " " << quote(r.name) << " " << r.file << " "
                << r.line << " " << r.col << " " << r.fstart << " " << r.fcount
                << " " << r.size << " " << r.flags << "\n";
        }
        for (size_t i = 0; i < fields.size(); ++i) {
            const FieldRec& f = fields[i];
            out << "field " << i << " " << f.rec << " " << quote(f.name) << " "
                << f.type << " " << f.offset << " " << f.flags << " " << f.file
                << " " << f.line << " " << f.col << "\n";
        }
        for (size_t i = 0; i < enums.size(); ++i) {
            const EnumRec& e = enums[i];
            out << "enum " << i << " " << quote(e.name) << " " << e.file << " "
                << e.line << " " << e.col << " " << e.type << " " << e.cstart
                << " " << e.ccount << " " << e.flags << "\n";
        }
        for (size_t i = 0; i < enumConsts.size(); ++i) {
            const EnumConstRec& c = enumConsts[i];
            out << "enumconst " << i << " " << c.en << " " << quote(c.name) << " "
                << c.type << " " << hex64(c.value) << " " << c.file << " "
                << c.line << " " << c.col << "\n";
        }
        for (size_t i = 0; i < typedefs.size(); ++i) {
            const TypedefRec& t = typedefs[i];
            out << "typedef " << i << " " << quote(t.name) << " " << t.type << " "
                << t.file << " " << t.line << " " << t.col << "\n";
        }
        for (size_t i = 0; i < funcs.size(); ++i) {
            const FuncRec& f = funcs[i];
            out << "func " << i << " " << quote(f.name) << " " << f.ret << " "
                << f.file << " " << f.line << " " << f.col << " " << f.flags << " "
                << f.pstart << " " << f.pcount << " " << f.body << "\n";
        }
        for (size_t i = 0; i < params.size(); ++i) {
            const ParamRec& p = params[i];
            out << "param " << i << " " << p.func << " " << p.var << " "
                << quote(p.name) << " " << p.type << " " << p.file << " " << p.line
                << " " << p.col << " " << p.flags << "\n";
        }
        for (size_t i = 0; i < globals.size(); ++i) {
            const GlobalRec& g = globals[i];
            out << "global " << i << " " << quote(g.name) << " " << g.type << " "
                << g.file << " " << g.line << " " << g.col << " " << g.flags << " "
                << g.initkind << " " << hex64(g.init) << "\n";
        }
        for (size_t i = 0; i < nodes.size(); ++i) {
            const NodeRec& n = nodes[i];
            out << "node " << i << " " << n.kind << " " << n.type << " " << n.file
                << " " << n.line << " " << n.col << " " << n.flags << " "
                << hex64(n.eval) << " " << n.a << " " << n.b << " " << n.c << " "
                << n.d << " " << n.e << " " << n.list << " " << n.next << " "
                << quote(n.s1) << " " << quote(n.s2) << "\n";
        }
        for (size_t i = 0; i < comments.size(); ++i) {
            const CommentRec& c = comments[i];
            out << "comment " << i << " " << c.file << " " << c.start << " "
                << c.end << " " << quote(c.text) << "\n";
        }
        return out.str();
    }
};

class DumpConsumer : public ASTConsumer {
public:
    explicit DumpConsumer(Dumper& d) : D(d) {}
    void HandleTranslationUnit(ASTContext& ctx) override {
        Output = D.run(ctx.getTranslationUnitDecl());
    }
    Dumper& D;
    std::string Output;
};

class DumpAction : public ASTFrontendAction {
public:
    explicit DumpAction(Dumper& d) : D(d) {}
    std::unique_ptr<ASTConsumer> CreateASTConsumer(CompilerInstance&, llvm::StringRef) override {
        return std::make_unique<DumpConsumer>(D);
    }
    Dumper& D;
};

class DumpFactory : public clang::tooling::FrontendActionFactory {
public:
    explicit DumpFactory(Dumper& d) : D(d) {}
    std::unique_ptr<clang::FrontendAction> create() override {
        return std::make_unique<DumpAction>(D);
    }
    Dumper& D;
};

struct Options {
    std::string input;
    std::string output;
    std::string target = "x86_64-unknown-linux-gnu";
    std::vector<std::string> definitions;
    std::vector<std::string> includeDirs;
    bool help = false;
    bool version = false;
};

} // namespace

int main(int argc, char** argv) {
    Options opt;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto need = [&](const char* what) -> std::string {
            if (i + 1 >= argc) {
                std::cerr << "zincar-cdump: missing argument after " << what << "\n";
                std::exit(2);
            }
            return argv[++i];
        };
        if (a == "-h" || a == "--help") opt.help = true;
        else if (a == "--version") opt.version = true;
        else if (a == "-o") opt.output = need("-o");
        else if (a.rfind("-o", 0) == 0 && a.size() > 2) opt.output = a.substr(2);
        else if (a == "--target") opt.target = need("--target");
        else if (a == "-D" || a.rfind("-D", 0) == 0) {
            opt.definitions.push_back(a == "-D" ? need("-D") : a.substr(2));
        } else if (a == "-I" || a.rfind("-I", 0) == 0) {
            opt.includeDirs.push_back(a == "-I" ? need("-I") : a.substr(2));
        } else if (!a.empty() && a[0] == '-') {
            std::cerr << "zincar-cdump: unknown option: " << a << "\n";
            return 2;
        } else {
            if (!opt.input.empty()) {
                std::cerr << "zincar-cdump: only one input file is supported\n";
                return 2;
            }
            opt.input = a;
        }
    }
    if (opt.help) {
        std::cout <<
            "usage: zincar-cdump [options] INPUT.c -o OUTPUT.dump\n"
            "\n"
            "Thin Clang frontend adapter: preprocess, parse and semantically analyze\n"
            "a C translation unit and emit a deterministic neutral AST/type/layout dump\n"
            "(schema 1) for the Zincar translator. Translation policy, reachability,\n"
            "naming, diagnostics wording and source emission belong to the Zincar tool.\n"
            "\n"
            "options:\n"
            "  -o FILE             output dump file (required)\n"
            "  --target TRIPLE     Clang target triple (default x86_64-unknown-linux-gnu)\n"
            "  -D NAME[=VALUE]     preprocessor definition (repeatable)\n"
            "  -I DIR              preprocessor include directory (repeatable)\n"
            "  --version           print adapter and Clang version\n"
            "  -h, --help          show this help\n";
        return 0;
    }
    if (opt.version) {
        std::cout << "zincar-cdump " << ZTR_VERSION << " (Clang " << ZTR_CLANG_VERSION
                  << " LibTooling, schema " << SCHEMA << ")\n";
        return 0;
    }
    if (opt.input.empty()) {
        std::cerr << "zincar-cdump: no input file\n";
        return 2;
    }
    if (opt.output.empty()) {
        std::cerr << "zincar-cdump: no output file (-o)\n";
        return 2;
    }

    std::vector<std::string> args;
    args.push_back(ZTR_CLANG_EXE);
    args.push_back("-x");
    args.push_back("c");
    args.push_back("-std=c99");
    args.push_back("--target=" + opt.target);
    args.push_back("-fsyntax-only");
    args.push_back("-Wno-everything");
    args.push_back("-ffp-contract=off");
    args.push_back("-fno-color-diagnostics");
    args.push_back("-ferror-limit=0");
    args.push_back("-fparse-all-comments");
    if (ZTR_RESOURCE_DIR[0] != '\0')
        args.push_back(std::string("-resource-dir=") + ZTR_RESOURCE_DIR);
    for (const auto& d : opt.definitions) args.push_back("-D" + d);
    for (const auto& inc : opt.includeDirs) args.push_back("-I" + inc);

    clang::tooling::FixedCompilationDatabase db(".", args);
    std::vector<std::string> inputs{opt.input};
    clang::tooling::ClangTool tool(db, inputs);

    // Dumper requires ASTContext; create it in HandleTranslationUnit.
    struct LazyFactory : clang::tooling::FrontendActionFactory {
        std::string output;
        std::unique_ptr<clang::FrontendAction> create() override {
            struct LazyAction : clang::ASTFrontendAction {
                std::string* output;
                explicit LazyAction(std::string* o) : output(o) {}
                std::unique_ptr<clang::ASTConsumer> CreateASTConsumer(
                    CompilerInstance&, llvm::StringRef) override {
                    struct LazyConsumer : clang::ASTConsumer {
                        std::string* output;
                        explicit LazyConsumer(std::string* o) : output(o) {}
                        void HandleTranslationUnit(clang::ASTContext& ctx) override {
                            Dumper dumper(ctx);
                            *output = dumper.run(ctx.getTranslationUnitDecl());
                        }
                    };
                    return std::make_unique<LazyConsumer>(output);
                }
            };
            return std::make_unique<LazyAction>(&output);
        }
    };
    LazyFactory factory;
    int rc = tool.run(&factory);
    if (rc != 0) {
        std::cerr << "zincar-cdump: Clang frontend failed for " << opt.input << "\n";
        return 1;
    }
    std::ofstream out(opt.output, std::ios::binary | std::ios::trunc);
    if (!out) {
        std::cerr << "zincar-cdump: cannot open output " << opt.output << "\n";
        return 1;
    }
    out << factory.output;
    out.close();
    if (!out) {
        std::cerr << "zincar-cdump: write failed for " << opt.output << "\n";
        return 1;
    }
    return 0;
}
