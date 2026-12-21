#ifndef ZTR_SOURCE_WRITER_H
#define ZTR_SOURCE_WRITER_H

#include <ostream>
#include <string>
#include <string_view>
#include <variant>
#include <vector>

namespace ztr {

// Target source syntax only: callers make semantic decisions and supply
// expressions and statement preludes in evaluation order.
class SourceWriter {
public:
    struct LoopTest {
        std::string condition;
        std::vector<std::string> prelude;
    };

    struct Variable {
        std::string name;
        std::string type;
        std::string value;
    };

    struct Assignment {
        std::string lhs;
        std::string rhs;
    };

    static std::string assignment(const Assignment& update) {
        return update.lhs + " = " + update.rhs;
    }

    enum class CompoundOp { Add, Subtract, Multiply, Divide };

    // Schema v1 describes a discarded read/modify/write of a signed i64
    // local. Emit portable assignment syntax, independent of printer sugar.
    static std::string normalizedUpdate(const Assignment& update, CompoundOp op, bool handoff) {
        std::string_view token;
        switch (op) {
            case CompoundOp::Add: token = " + "; break;
            case CompoundOp::Subtract: token = " - "; break;
            case CompoundOp::Multiply: token = " * "; break;
            case CompoundOp::Divide: token = " / "; break;
        }
        const std::string marker = handoff ? "// zincar-source-v1: update-i64\n" : "";
        return marker + assignment({update.lhs, "(" + update.lhs + std::string(token) + update.rhs + ")"});
    }

    using ForInitializer = std::variant<std::monostate, Variable, Assignment>;

    template <class Body>
    void forLoop(int depth, const ForInitializer& init, std::string_view condition,
                 const Assignment* update, Body body) {
        out << prefix(depth) << "for (";
        if (auto* decl = std::get_if<Variable>(&init))
            out << "var " << decl->name << ": " << decl->type << " = " << decl->value;
        else if (auto* store = std::get_if<Assignment>(&init))
            out << assignment(*store);
        out << ';';
        if (!condition.empty()) out << ' ' << condition;
        out << ';';
        if (update) out << ' ' << assignment(*update);
        out << ") {\n";
        body(depth + 1);
        out << prefix(depth) << "}\n";
    }

    // Prelude strings are initially unindented. Preserve the historical
    // prefix of the first line in post-test loops until a common formatter
    // owns all indentation.
    enum class PreludePrefix { None, Indent };

    explicit SourceWriter(std::ostream& out) : out(out) {}

    template <class Body>
    void whileLoop(int depth, std::string_view condition, Body body) {
        out << prefix(depth) << "while (" << condition << ") {\n";
        body(depth + 1);
        out << prefix(depth) << "}\n";
    }

    template <class Body>
    void preTestLoop(int depth, const LoopTest& test, Body body) {
        if (test.prelude.empty()) {
            whileLoop(depth, test.condition, body);
            return;
        }
        whileLoop(depth, "1", [&](int inner) {
            breakUnless(inner, test, PreludePrefix::None);
            body(inner);
        });
    }

    void breakUnless(int depth, const LoopTest& test, PreludePrefix preludePrefix) {
        const std::string ind = prefix(depth);
        for (const auto& step : test.prelude) {
            if (preludePrefix == PreludePrefix::Indent) out << ind;
            out << step << "\n";
        }
        if (test.condition == "1") return;
        if (test.condition == "0") {
            out << ind << "break;\n";
            return;
        }
        out << ind << "if (!(" << test.condition << ")) { break; }\n";
    }

    template <class Body>
    void ifZero(int depth, std::string_view value, Body body) {
        out << prefix(depth) << "if (" << value << " == 0) {\n";
        body(depth + 1);
        out << prefix(depth) << "}\n";
    }

    void declareFirstIteration(int depth, std::string_view flag) {
        out << prefix(depth) << "var " << flag << ": i64 = 1;\n";
    }

    void clearFirstIteration(int depth, std::string_view flag) {
        out << prefix(depth) << flag << " = 0;\n";
    }

private:
    std::ostream& out;

    static std::string prefix(int depth) {
        return std::string(static_cast<std::size_t>(depth) * 4, ' ');
    }
};

} // namespace ztr

#endif
