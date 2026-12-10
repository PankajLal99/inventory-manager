#!/usr/bin/env node

/**
 * STATIC PERFORMANCE ANALYSIS
 * Analyzes codebase metrics without requiring a running server
 */

import fs from 'fs';
import path from 'path';
import { exec } from 'child_process';
import { promisify } from 'util';
import { fileURLToPath } from 'url';

const execAsync = promisify(exec);
const __dirname = path.dirname(fileURLToPath(import.meta.url));

const metrics = {
  timestamp: new Date().toISOString(),
  phase: 'BEFORE_OPTIMIZATION',
  analysis: {
    components: {},
    pages: {},
    hooks: {},
    apis: {},
    bundles: {},
  },
  summary: {},
};

/**
 * Analyze all TypeScript/React files
 */
async function analyzeAllFiles() {
  console.log('🔍 Analyzing all source files...\n');
  
  const srcDir = './src';
  const fileStats = {};
  let totalLines = 0;
  let totalFiles = 0;
  
  try {
    // Get all tsx/ts files with line counts
    const { stdout } = await execAsync(
      `find ${srcDir} -name "*.tsx" -o -name "*.ts" | grep -v node_modules | sort`
    );
    
    const files = stdout.split('\n').filter(f => f.trim());
    
    for (const file of files) {
      if (!file) continue;
      
      try {
        const { stdout: linesOutput } = await execAsync(`wc -l < "${file}"`);
        const lines = parseInt(linesOutput.trim());
        totalLines += lines;
        totalFiles++;
        
        // Get file size
        const stats = fs.statSync(file);
        const sizeKb = (stats.size / 1024).toFixed(2);
        
        // Categorize file
        const relativePath = file.replace(srcDir + '/', '');
        const category = relativePath.includes('pages/') ? 'pages' :
                        relativePath.includes('components/') ? 'components' :
                        relativePath.includes('hooks/') ? 'hooks' :
                        relativePath.includes('lib/') ? 'lib' : 'other';
        
        if (!fileStats[category]) fileStats[category] = [];
        fileStats[category].push({
          file: relativePath,
          lines,
          sizeKb: parseFloat(sizeKb),
        });
      } catch (err) {
        // Skip files that can't be read
      }
    }
    
    // Sort by size
    for (const category in fileStats) {
      fileStats[category].sort((a, b) => b.lines - a.lines);
    }
    
    metrics.analysis.fileStats = fileStats;
    metrics.summary.totalFiles = totalFiles;
    metrics.summary.totalLinesOfCode = totalLines;
    
    console.log(`✅ Analyzed ${totalFiles} files with ${totalLines.toLocaleString()} lines of code\n`);
    
    // Show largest files
    console.log('📊 Largest Components/Pages:\n');
    const allFiles = Object.values(fileStats).flat();
    allFiles.sort((a, b) => b.lines - a.lines).slice(0, 15).forEach(f => {
      console.log(`  ${f.file.padEnd(50)} ${f.lines.toString().padStart(5)} lines (${f.sizeKb}KB)`);
    });
    
  } catch (error) {
    console.error('❌ Error analyzing files:', error.message);
  }
}

/**
 * Count useEffect, useQuery, useState, etc.
 */
async function analyzeHooks() {
  console.log('\n\n🪝 Analyzing React Hooks Usage...\n');
  
  const hookCounts = {
    useEffect: 0,
    useQuery: 0,
    useState: 0,
    useMemo: 0,
    useCallback: 0,
    useRef: 0,
    useContext: 0,
    useReducer: 0,
    custom: 0,
  };
  
  const fileHooks = {};
  
  try {
    for (const [hook, pattern] of Object.entries({
      useEffect: 'useEffect',
      useQuery: 'useQuery',
      useState: 'useState',
      useMemo: 'useMemo',
      useCallback: 'useCallback',
      useRef: 'useRef',
      useContext: 'useContext',
      useReducer: 'useReducer',
      custom: 'use[A-Z]',
    })) {
      const { stdout } = await execAsync(
        `grep -r "${pattern}" ./src --include="*.tsx" --include="*.ts" | grep -c "^"`
      );
      hookCounts[hook] = parseInt(stdout) || 0;
    }
    
    // Get hooks per file for pages
    const { stdout: pagesOutput } = await execAsync(
      `find ./src/pages -name "*.tsx" -exec sh -c 'echo "=== {} ===" && grep -c "useEffect\\|useQuery\\|useState" "$1" 2>/dev/null || echo 0' _ {} \\;`
    );
    
    console.log('📈 Total Hook Usage Across Codebase:\n');
    for (const [hook, count] of Object.entries(hookCounts)) {
      console.log(`  ${hook.padEnd(15)} ${count.toString().padStart(4)} occurrences`);
    }
    
    const totalHooks = Object.values(hookCounts).reduce((a, b) => a + b, 0);
    console.log(`\n  ${'TOTAL'.padEnd(15)} ${totalHooks.toString().padStart(4)} hooks`);
    
    metrics.analysis.hooks = hookCounts;
    metrics.summary.totalHooks = totalHooks;
    
  } catch (error) {
    console.error('❌ Error analyzing hooks:', error.message);
  }
}

/**
 * Analyze API endpoint calls
 */
async function analyzeAPIs() {
  console.log('\n\n🌐 Analyzing API Endpoint Usage...\n');
  
  const apiPatterns = {
    'customers': 0,
    'products': 0,
    'invoices': 0,
    'purchases': 0,
    'vendors': 0,
    'expenses': 0,
    'groups': 0,
    'stock-ordering': 0,
    'me': 0,
    'settings': 0,
  };
  
  try {
    for (const [endpoint, pattern] of Object.entries(apiPatterns)) {
      const { stdout } = await execAsync(
        `grep -r "'/${pattern}\\|"/${pattern}" ./src --include="*.tsx" --include="*.ts" | wc -l`
      );
      apiPatterns[endpoint] = parseInt(stdout) || 0;
    }
    
    console.log('📡 API Endpoint Call Frequency:\n');
    const sorted = Object.entries(apiPatterns)
      .sort((a, b) => b[1] - a[1])
      .filter(([_, count]) => count > 0);
    
    for (const [endpoint, count] of sorted) {
      console.log(`  /${endpoint.padEnd(20)} ${count.toString().padStart(3)} calls`);
    }
    
    metrics.analysis.apis = apiPatterns;
    
  } catch (error) {
    console.error('❌ Error analyzing APIs:', error.message);
  }
}

/**
 * Analyze bundle by running build
 */
async function analyzeBuild() {
  console.log('\n\n📦 Analyzing Build Output...\n');
  
  try {
    console.log('Building application...');
    const { stdout } = await execAsync('npm run build 2>&1', { 
      timeout: 180000,
      cwd: process.cwd()
    });
    
    console.log('✅ Build complete\n');
    
    // Parse build output for sizes
    const lines = stdout.split('\n');
    const bundleInfo = {
      files: [],
      totalSize: 0,
    };
    
    lines.forEach(line => {
      // Look for lines with file sizes
      const match = line.match(/dist\/.*?\.\w+.*?(\d+\.?\d*)\s*kb/i);
      if (match) {
        const filename = line.match(/dist\/.*?/)?.[0];
        const size = parseFloat(match[1]);
        if (filename) {
          bundleInfo.files.push({ file: filename, size });
          bundleInfo.totalSize += size;
        }
      }
    });
    
    console.log('📊 Bundle Size Analysis:\n');
    bundleInfo.files
      .sort((a, b) => b.size - a.size)
      .slice(0, 20)
      .forEach(f => {
        console.log(`  ${f.file.padEnd(50)} ${f.size.toFixed(2).padStart(8)}KB`);
      });
    
    if (bundleInfo.totalSize > 0) {
      console.log(`\n  ${'TOTAL'.padEnd(50)} ${bundleInfo.totalSize.toFixed(2).padStart(8)}KB`);
    }
    
    metrics.analysis.bundles = bundleInfo;
    metrics.summary.totalBundleSize = bundleInfo.totalSize;
    
  } catch (error) {
    console.error('❌ Error analyzing build:', error.message);
  }
}

/**
 * Generate comparison with targets
 */
function generateOptimizationTargets() {
  console.log('\n\n🎯 Optimization Targets & Goals:\n');
  
  const summary = metrics.summary;
  const targets = {
    totalLinesOfCode: { current: summary.totalLinesOfCode, target: summary.totalLinesOfCode * 0.80, goal: 'Reduce by 20%' },
    totalHooks: { current: summary.totalHooks, target: summary.totalHooks * 0.60, goal: 'Reduce by 40%' },
    totalBundleSize: { current: summary.totalBundleSize, target: summary.totalBundleSize * 0.75, goal: 'Reduce by 25%' },
  };
  
  for (const [metric, data] of Object.entries(targets)) {
    if (data.current > 0) {
      const reduction = (((data.current - data.target) / data.current) * 100).toFixed(1);
      console.log(`\n📌 ${metric}`);
      console.log(`   Current:  ${data.current.toLocaleString()}`);
      console.log(`   Target:   ${Math.round(data.target).toLocaleString()}`);
      console.log(`   Goal:     ${data.goal} (${reduction}%)`);
    }
  }
  
  metrics.summary.optimizationTargets = targets;
}

/**
 * Save metrics to JSON
 */
function saveMetrics() {
  const filename = `BENCHMARK_BEFORE_${new Date().toISOString().split('T')[0]}.json`;
  fs.writeFileSync(path.join(process.cwd(), filename), JSON.stringify(metrics, null, 2));
  console.log(`\n\n✅ Detailed metrics saved to: ${filename}`);
}

/**
 * Generate markdown report
 */
function generateMarkdownReport() {
  let markdown = '# 📊 BEFORE Optimization Benchmark Report\n\n';
  markdown += `**Timestamp:** ${metrics.timestamp}\n\n`;
  
  markdown += '## 📈 Summary Metrics\n\n';
  markdown += `- **Total Files:** ${metrics.summary.totalFiles}\n`;
  markdown += `- **Total Lines of Code:** ${metrics.summary.totalLinesOfCode?.toLocaleString() || 'N/A'}\n`;
  markdown += `- **Total React Hooks:** ${metrics.summary.totalHooks}\n`;
  markdown += `- **Bundle Size:** ${metrics.summary.totalBundleSize?.toFixed(2) || 'N/A'}KB\n`;
  
  if (metrics.analysis.hooks) {
    markdown += '\n## 🪝 Hooks Analysis\n\n';
    markdown += '| Hook Type | Count |\n';
    markdown += '|-----------|-------|\n';
    for (const [hook, count] of Object.entries(metrics.analysis.hooks)) {
      markdown += `| ${hook} | ${count} |\n`;
    }
  }
  
  if (metrics.analysis.apis) {
    markdown += '\n## 🌐 API Usage\n\n';
    markdown += '| Endpoint | Calls |\n';
    markdown += '|----------|-------|\n';
    Object.entries(metrics.analysis.apis)
      .sort((a, b) => b[1] - a[1])
      .filter(([_, count]) => count > 0)
      .slice(0, 10)
      .forEach(([endpoint, count]) => {
        markdown += `| ${endpoint} | ${count} |\n`;
      });
  }
  
  if (metrics.analysis.fileStats?.pages) {
    markdown += '\n## 📄 Largest Pages\n\n';
    markdown += '| File | Lines | Size |\n';
    markdown += '|------|-------|------|\n';
    metrics.analysis.fileStats.pages
      .slice(0, 10)
      .forEach(f => {
        markdown += `| ${f.file} | ${f.lines} | ${f.sizeKb}KB |\n`;
      });
  }
  
  if (metrics.summary.optimizationTargets) {
    markdown += '\n## 🎯 Optimization Targets\n\n';
    for (const [metric, data] of Object.entries(metrics.summary.optimizationTargets)) {
      if (data.current > 0) {
        markdown += `### ${metric}\n`;
        markdown += `- Current: ${data.current.toLocaleString()}\n`;
        markdown += `- Target: ${Math.round(data.target).toLocaleString()}\n`;
        markdown += `- Goal: ${data.goal}\n\n`;
      }
    }
  }
  
  const reportFile = `BENCHMARK_BEFORE.md`;
  fs.writeFileSync(path.join(process.cwd(), reportFile), markdown);
  console.log(`✅ Markdown report saved to: ${reportFile}`);
}

/**
 * Main execution
 */
async function main() {
  console.log('═'.repeat(70));
  console.log('🚀 PERFORMANCE BENCHMARK - BEFORE OPTIMIZATION');
  console.log('═'.repeat(70));
  console.log();
  
  await analyzeAllFiles();
  await analyzeHooks();
  await analyzeAPIs();
  await analyzeBuild();
  generateOptimizationTargets();
  saveMetrics();
  generateMarkdownReport();
  
  console.log('\n' + '═'.repeat(70));
  console.log('✅ Benchmark Complete!');
  console.log('═'.repeat(70));
}

main().catch(error => {
  console.error('Fatal error:', error);
  process.exit(1);
});
