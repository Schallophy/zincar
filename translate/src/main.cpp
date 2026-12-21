#include "ztr/options.h"
#include "ztr/translator.h"

#include <clang/AST/ASTConsumer.h>
#include <clang/AST/ASTContext.h>
#include <clang/AST/Decl.h>
#include <clang/Frontend/CompilerInstance.h>
#include <clang/Frontend/FrontendAction.h>
#include <clang/Tooling/CompilationDatabase.h>
#include <clang/Tooling/Tooling.h>

#include <fstream>
#include <iostream>
#include <memory>
#include <sstream>

#ifndef ZTR_RESOURCE_DIR
#define ZTR_RESOURCE_DIR ""
#endif
#ifndef ZTR_CLANG_EXE
#define ZTR_CLANG_EXE "clang"
#endif

namespace {

class TranslateConsumer : public clang::ASTConsumer {
public:
    explicit TranslateConsumer(ztr::Translator& t) : T(t) {}
    void HandleTranslationUnit(clang::ASTContext& ctx) override {
        T.run(ctx, ctx.getTranslationUnitDecl());
    }
private:
    ztr::Translator& T;
};

class TranslateAction : public clang::ASTFrontendAction {
public:
    explicit TranslateAction(ztr::Translator& t) : T(t) {}
    std::unique_ptr<clang::ASTConsumer> CreateASTConsumer(clang::CompilerInstance&, clang::StringRef) override {
        return std::make_unique<TranslateConsumer>(T);
    }
private:
    ztr::Translator& T;
};

class TranslateActionFactory : public clang::tooling::FrontendActionFactory {
public:
    explicit TranslateActionFactory(ztr::Translator& t) : T(t) {}
    std::unique_ptr<clang::FrontendAction> create() override {
        return std::make_unique<TranslateAction>(T);
    }
private:
    ztr::Translator& T;
};

} // namespace

int main(int argc, char** argv) {
    ztr::Options opt;
    std::string err;
    if (!ztr::parseOptions(argc, argv, opt, err)) {
        std::cerr << "zincartr: " << err << "\n";
        return 2;
    }
    if (opt.showHelp) { ztr::printHelp(); return 0; }
    if (opt.showVersion) { ztr::printVersion(); return 0; }
    if (opt.listFeatures) { ztr::printFeatures(); return 0; }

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
    if (ZTR_RESOURCE_DIR[0] != '\0') {
        args.push_back(std::string("-resource-dir=") + ZTR_RESOURCE_DIR);
    }
    for (const auto& d : opt.definitions) args.push_back("-D" + d);
    for (const auto& inc : opt.includeDirs) args.push_back("-I" + inc);

    clang::tooling::FixedCompilationDatabase db(".", args);
    std::vector<std::string> files{opt.input};
    clang::tooling::ClangTool tool(db, files);

    ztr::Translator translator(opt);
    TranslateActionFactory factory(translator);
    int rc = tool.run(&factory);
    if (rc != 0) {
        std::cerr << "zincartr: Clang frontend failed for " << opt.input << "\n";
        return 1;
    }
    for (const auto& d : translator.diagnostics()) std::cerr << d << "\n";
    if (translator.failed()) {
        std::cerr << "zincartr: translation failed; no output written\n";
        return 1;
    }
    std::ofstream out(opt.output, std::ios::binary | std::ios::trunc);
    if (!out) {
        std::cerr << "zincartr: cannot open output " << opt.output << "\n";
        return 1;
    }
    out << translator.output();
    out.close();
    if (!out) {
        std::cerr << "zincartr: write failed for " << opt.output << "\n";
        return 1;
    }
    return 0;
}
