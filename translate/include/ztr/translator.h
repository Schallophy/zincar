#pragma once

#include "ztr/source_writer.h"

#include "ztr/options.h"

#include <clang/AST/ASTContext.h>
#include <clang/AST/Decl.h>
#include <clang/AST/DeclCXX.h>
#include <clang/AST/ExprCXX.h>
#include <clang/AST/RecordLayout.h>
#include <clang/AST/Expr.h>
#include <clang/AST/Stmt.h>
#include <clang/AST/Type.h>
#include <clang/Basic/Diagnostic.h>
#include <clang/Basic/SourceManager.h>

#include <map>
#include <memory>
#include <set>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

namespace clang {
class ASTUnit;
class CompilerInstance;
}

namespace ztr {

// Normalize generated expression parentheses using Zincar operator precedence.
// Returns the input unchanged when the text is not a recognized expression.
std::string normalizeExpression(const std::string& expr);

// Remove redundant outer parentheses when an expression stands alone.
inline std::string stripWholeParens(const std::string& s) {
    std::string t = s;
    while (t.size() >= 2 && t.front() == '(' && t.back() == ')') {
        int depth = 0;
        bool whole = true;
        for (size_t i = 0; i < t.size(); ++i) {
            if (t[i] == '(') ++depth;
            else if (t[i] == ')') {
                --depth;
                if (depth == 0 && i + 1 != t.size()) { whole = false; break; }
            }
        }
        if (!whole || depth != 0) break;
        t = t.substr(1, t.size() - 2);
    }
    return t;
}

inline bool isKnownBuiltinName(llvm::StringRef name, llvm::StringRef& helper) {
    if (name == "memcpy" || name == "__builtin_memcpy") { helper = "memcpy"; return true; }
    if (name == "memset" || name == "__builtin_memset") { helper = "memset"; return true; }
    if (name == "memcmp" || name == "__builtin_memcmp") { helper = "memcmp"; return true; }
    if (name == "__builtin_bswap32") { helper = "bswap32"; return true; }
    if (name == "__builtin_bswap64") { helper = "bswap64"; return true; }
    if (name == "__builtin_rotateleft32" || name == "__builtin_stdc_rotate_left") { helper = "rotl32"; return true; }
    if (name == "__builtin_rotateleft64") { helper = "rotl64"; return true; }
    return false;
}

struct IntInfo {
    unsigned bits = 0;
    bool isUnsigned = false;
    bool isBool = false;
    bool valid = false;
};

enum class FloatKind {
    None,
    F32,
    F64,
    Unsupported,
};

struct Val {
    std::string code;
    clang::QualType qt;
    bool noCode = false; // expression produced statements only (e.g. cast to void)
    clang::QualType codeType; // exact static Zincar type when it differs from qt
    Val() = default;
    Val(std::string c, clang::QualType q, bool n = false)
        : code(std::move(c)), qt(q), noCode(n) {}
    Val(std::string c, clang::QualType q, bool n, clang::QualType ct)
        : code(std::move(c)), qt(q), noCode(n), codeType(ct) {}
};

struct LocalInfo {
    std::string zname;
    std::string storageName;
    bool addressTaken = false;
    bool isStruct = false;
    bool isArray = false;
};

struct LoopCtx {
    const clang::Stmt* stmt = nullptr;
    const clang::Expr* inc = nullptr; // C for increment expression, if any
    bool hasInc = false;
};

class Translator {
public:
    explicit Translator(const Options& opt);
    ~Translator();

    bool run(clang::ASTContext& ctx, clang::TranslationUnitDecl* tu);
    const std::string& output() const { return output_; }
    const std::vector<std::string>& diagnostics() const { return diagnostics_; }
    bool failed() const { return hadError; }

    // --- shared with expr.cpp ---
    clang::ASTContext* Ctx = nullptr;
    clang::SourceManager* SM = nullptr;
    const Options& opt;

    void error(const clang::SourceLocation& loc, const std::string& msg);
    void errorAtDecl(const clang::Decl* d, const std::string& msg);
    void errorNoLoc(const std::string& msg);
    bool hasErrors() const { return hadError; }

    bool isProjectLoc(const clang::SourceLocation& loc) const;
    bool isProjectDecl(const clang::Decl* d) const;
    const clang::FunctionDecl* definitionOf(const clang::FunctionDecl* fd) const;

    // types
    bool intInfo(clang::QualType qt, IntInfo& out) const;
    FloatKind floatKind(clang::QualType qt) const;
    bool isSupportedFloat(clang::QualType qt) const;
    std::string floatZeroLiteral(clang::QualType qt) const;
    std::string floatOneLiteral(clang::QualType qt) const;
    std::string formatFloatBits(clang::QualType qt, uint64_t bits) const;
    bool checkFloatFeatures(const clang::Expr* e);
    bool isVoidType(clang::QualType qt) const;
    bool isPointerType(clang::QualType qt) const;
    bool isRecordType(clang::QualType qt) const;
    bool isArrayType(clang::QualType qt) const;
    const clang::RecordDecl* recordOf(clang::QualType qt) const;
    clang::QualType pointeeOf(clang::QualType qt) const;
    std::string zincarType(clang::QualType qt);
    std::string zincarIntType(clang::QualType qt);
    std::string zincarPointerType(clang::QualType pointee);
    std::string trivialPointerType(clang::QualType qt);
    bool isIntegerOrBool(clang::QualType qt) const;
    bool checkValueType(clang::QualType qt, const clang::SourceLocation& loc, const char* what);
    std::string recordName(const clang::RecordDecl* rd) const;
    std::string fieldName(const clang::FieldDecl* fd) const;

    const clang::VarDecl* localKey(const clang::VarDecl* vd) const;
    std::map<const clang::VarDecl*, const clang::VarDecl*> paramAlias;
    std::string sanitizeLocal(const std::string& name);
    std::string freshTemp(const std::string& stem = "tmp");
    std::string helperCall(const std::string& name);
    void useHelper(const std::string& name);

    // expression emission
    Val emitExpr(const clang::Expr* e, std::vector<std::string>& pre, bool discard = false);
    Val emitLValue(const clang::Expr* e, std::vector<std::string>& pre, bool stabilize);
    std::string emitLValueAddress(const clang::Expr* e, std::vector<std::string>& pre);
    std::string convertTo(const Val& v, clang::QualType to, std::vector<std::string>& pre,
                          const clang::SourceLocation& loc,
                          clang::QualType* outCodeType = nullptr);
    std::string emitCondition(const clang::Expr* e, std::vector<std::string>& pre);
    bool hasSideEffects(const clang::Expr* e) const;
    bool tryEvalInt(const clang::Expr* e, long long& out) const;
    bool isTruthValueExpr(const clang::Expr* e) const;
    bool tryEvalPureInt(const clang::Expr* e, long long& out) const;
    std::string emitPointerAdd(const Val& ptrVal, const Val& idxVal, bool subtract,
                               std::vector<std::string>& pre, const clang::SourceLocation& loc);
    std::string emitPointerDiff(const Val& lhs, const Val& rhs,
                                std::vector<std::string>& pre, const clang::SourceLocation& loc);
    std::string emitShift(const clang::BinaryOperator* bo, const Val& lhs, const Val& rhs,
                          std::vector<std::string>& pre);
    std::string emitIntegerBinop(const clang::BinaryOperator* bo, const Val& lhs, const Val& rhs,
                                 std::vector<std::string>& pre);
    std::string emitComparison(const clang::BinaryOperator* bo, const Val& lhs, const Val& rhs,
                               std::vector<std::string>& pre);
    Val emitUnary(const clang::UnaryOperator* uo, std::vector<std::string>& pre);
    std::string emitCall(const clang::CallExpr* ce, std::vector<std::string>& pre,
                         clang::QualType* outCodeType = nullptr);
    std::string emitStringLiteral(const clang::StringLiteral* sl) const;
    std::string emitIntLiteral(const clang::IntegerLiteral* il) const;
    std::string emitBitPattern(unsigned long long v) const;
    std::string escapeBytes(const std::string& s) const;
    std::vector<Val> evalCallArgs(const clang::CallExpr* ce, std::vector<std::string>& pre);
    bool ensureConvertibleForCall(clang::QualType from, clang::QualType to,
                                  const clang::SourceLocation& loc);
    std::string emitIncDec(const clang::UnaryOperator* uo, std::vector<std::string>& pre,
                           bool asStatement, SourceWriter::Assignment* assignment = nullptr);

    // statements
    void emitStmt(const clang::Stmt* s, int depth, std::ostringstream& out);
    void emitStmtToPre(const clang::Stmt* s, std::vector<std::string>& pre, int depth);
    SourceWriter::Assignment lowerAssignmentStatement(const clang::BinaryOperator* bo,
                                                       std::vector<std::string>& pre);
    void emitExprStatement(const clang::Expr* e, int depth, std::ostringstream& out);
    bool tryEmitSmallMemcpyToLocal(const clang::CallExpr* ce, std::vector<std::string>& pre);
    const clang::VarDecl* smallMemcpyLocalTarget(const clang::CallExpr* ce) const;
    void emitDeclStmt(const clang::DeclStmt* ds, int depth, std::ostringstream& out);
    void emitVarDecl(const clang::VarDecl* vd, int depth, std::ostringstream& out);
    std::string indent(int depth) const;
    void emitPrelude(std::ostringstream& out);
    void emitStructsAndConsts(std::ostringstream& out);
    void emitFunction(const clang::FunctionDecl* fd, std::ostringstream& out);
    void ensureFunctionLocals(const clang::FunctionDecl* fd);
    void collectAddressTaken(const clang::Stmt* body);
    void collectIdentifiers(const clang::Stmt* body);
    std::string commentBefore(const clang::SourceLocation& loc) const;

    // collection
    bool collectTranslationUnit(clang::TranslationUnitDecl* tu);
    void findEntriesAndReachability(clang::TranslationUnitDecl* tu);
    void collectDependencies();
    void collectTypeDependencies(clang::QualType qt);
    void addWantedGlobal(const clang::VarDecl* vd);
    void noteEnumConst(const clang::EnumConstantDecl* ec);
    void assignNames();
    bool validateStructLayout(const clang::RecordDecl* rd, std::string& why) const;
    bool layoutMatches(const clang::RecordDecl* rd) const;

    // current function state
    const clang::FunctionDecl* curFunc = nullptr;
    std::map<const clang::VarDecl*, LocalInfo> locals;
    std::set<std::string> usedLocalNames;
    std::set<std::string> sourceIdentifiers;
    int tempCounter = 0;
    std::vector<LoopCtx> loopStack;
    int switchDepth = 0;
    int unsupportedDepth = 0;
    bool floatEnvReported = false;

private:
    bool hadError = false;
    std::vector<std::string> diagnostics_;
    std::string output_;
    std::map<const clang::FunctionDecl*, std::string> funcNames;
    std::map<const clang::RecordDecl*, std::string> recordNames;
    std::map<const clang::FieldDecl*, std::string> fieldNames;
    std::map<const clang::EnumConstantDecl*, std::string> enumConstNames;
    std::map<const clang::EnumDecl*, std::vector<const clang::EnumConstantDecl*>> usedEnums;
    std::map<const clang::VarDecl*, std::string> globalNames;
    std::map<const clang::FunctionDecl*, const clang::FunctionDecl*> defs;
    std::set<const clang::FunctionDecl*> reachable;
    std::vector<const clang::FunctionDecl*> orderedFuncs;
    std::vector<const clang::RecordDecl*> orderedRecords;
    std::vector<const clang::VarDecl*> orderedGlobals;
    std::set<std::string> topNames;
    std::set<std::string> usedHelpers;
    std::set<const clang::RecordDecl*> wantedRecords;
    std::set<const clang::VarDecl*> wantedGlobals;
    std::set<const clang::FunctionDecl*> entrySet;
    std::set<std::string> reserved;
    bool collectedOk = true;
};

} // namespace ztr
