#pragma once
#include <string>
#include <vector>

namespace ztr {

struct Options {
    std::string input;
    std::string output;
    std::string module = "translated";
    std::string target = "x86_64-unknown-linux-gnu";
    std::vector<std::string> entries;
    std::vector<std::string> definitions;
    std::vector<std::string> includeDirs;
    std::string licenseFile;
    bool sourceHandoff = false;
    bool showHelp = false;
    bool showVersion = false;
    bool listFeatures = false;
};

bool parseOptions(int argc, char** argv, Options& opt, std::string& error);
void printHelp();
void printVersion();
void printFeatures();

} // namespace ztr
