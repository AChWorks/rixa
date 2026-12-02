// SPDX-License-Identifier: MPL-2.0
//go:build ignore

// Classify comment-only changes with Go's lexer, not regular expressions.
// This standalone standard-library tool never loads the product module.
package main

import (
	"encoding/json"
	"go/scanner"
	"go/token"
	"os"
	"reflect"
	"strings"
)

type pair struct{ Path, Before, After string }
type lexicalToken struct {
	Kind token.Token
	Text string
}

func significant(source string) ([]lexicalToken, bool) {
	fset := token.NewFileSet()
	f := fset.AddFile("", -1, len(source))
	var s scanner.Scanner
	valid := true
	s.Init(f, []byte(source), func(token.Position, string) { valid = false }, scanner.ScanComments)
	var result []lexicalToken
	previous := token.ILLEGAL
	for {
		pos, kind, text := s.Scan()
		if kind == token.EOF {
			break
		}
		if kind == token.COMMENT {
			// Build constraints, compiler/generator/linter instructions, cgo
			// and example output are not ordinary documentation.
			comment := strings.TrimSpace(strings.TrimPrefix(strings.TrimPrefix(text, "//"), "/*"))
			switch {
			case strings.HasPrefix(comment, "go:build"), strings.HasPrefix(comment, "+build"):
				// Keep the complete prefix: blank lines and placement matter.
				result = append(result, lexicalToken{kind, source[:f.Offset(pos)] + text})
			case strings.HasPrefix(comment, "go:"), strings.HasPrefix(comment, "line "),
				strings.HasPrefix(comment, "export "), strings.HasPrefix(comment, "extern "),
				strings.HasPrefix(comment, "nolint"), strings.HasPrefix(comment, "lint:"),
				strings.HasPrefix(comment, "Output:"), strings.HasPrefix(comment, "Unordered output:"):
				return nil, false
			}
			continue
		}
		if (kind == token.STRING && (text == "\"C\"" || text == "`C`")) ||
			(previous == token.FUNC && kind == token.IDENT && strings.HasPrefix(text, "Example")) {
			return nil, false
		}
		result = append(result, lexicalToken{kind, text})
		previous = kind
	}
	return result, valid && s.ErrorCount == 0
}

func main() {
	var pairs []pair
	if err := json.NewDecoder(os.Stdin).Decode(&pairs); err != nil {
		panic(err)
	}
	result := []string{}
	for _, p := range pairs {
		a, okA := significant(p.Before)
		b, okB := significant(p.After)
		if okA && okB && reflect.DeepEqual(a, b) {
			result = append(result, p.Path)
		}
	}
	if err := json.NewEncoder(os.Stdout).Encode(result); err != nil {
		panic(err)
	}
}
