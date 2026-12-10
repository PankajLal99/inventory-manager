#!/usr/bin/env node

/**
 * COMPREHENSIVE BENCHMARKING SCRIPT
 * Measures performance of all critical pages before optimization
 */

import fs from 'fs';
import path from 'path';
import { exec } from 'child_process';
import { promisify } from 'util';

const execAsync = promisify(exec);

// Configuration
const BASE_URL = 'http://localhost:5173';
const PAGES = [
  { name: 'POS', url: '/pos' },
  { name: 'Customers', url: '/customers' },
  { name: 'Products', url: '/products' },
  { name: 'Invoices', url: '/invoices' },
  { name: 'Purchases', url: '/purchases' },
  { name: 'Expenses', url: '/expenses' },
  { name: 'Vendors', url: '/vendors' },
  { name: 'Dashboard', url: '/' },
  { name: 'POS Repair', url: '/pos-repair' },
  { name: 'Reports', url: '/reports' },
  { name: 'Stock Ordering', url: '/stock-ordering' },
  { name: 'Settings', url: '/settings' },
];

// Metrics collection
const metrics = {
  timestamp: new Date().toISOString(),
  environment: process.env.NODE_ENV || 'development',
  pages: {},
};

/**
 * Run Lighthouse for a given page
 */
async function benchmarkPage(pageName, pageUrl) {
  console.log(`\n📊 Benchmarking ${pageName}...`);
  
  try {
    // Use Chrome's native performance metrics
    const command = `npx lighthouse "${BASE_URL}${pageUrl}" --output=json --chrome-flags="--headless" --quiet`;
    
    const { stdout } = await execAsync(command, { timeout: 60000 });
    const result = JSON.parse(stdout);
    
    const scores = {
      performance: result.categories.performance.score * 100,
      accessibility: result.categories.accessibility.score * 100,
      bestPractices: result.categories['best-practices'].score * 100,
      seo: result.categories.seo.score * 100,
      pwa: result.categories.pwa?.score ? result.categories.pwa.score * 100 : 0,
    };
    
    const timing = {
      firstContentfulPaint: result.audits['first-contentful-paint']?.numericValue || 0,
      largestContentfulPaint: result.audits['largest-contentful-paint']?.numericValue || 0,
      cumulativeLayoutShift: result.audits['cumulative-layout-shift']?.numericValue || 0,
      timeToInteractive: result.audits['interactive']?.numericValue || 0,
      speedIndex: result.audits['speed-index']?.numericValue || 0,
      totalBlockingTime: result.audits['total-blocking-time']?.numericValue || 0,
    };
    
    const bundleSize = {
      javaScript: result.audits['unminified-javascript']?.numericValue || 0,
      css: result.audits['unused-css-rules']?.numericValue || 0,
      images: result.audits['offscreen-images']?.numericValue || 0,
      unused: result.audits['unused-javascript']?.numericValue || 0,
    };
    
    metrics.pages[pageName] = {
      url: pageUrl,
      scores,
      timing,
      bundleSize,
      timestamp: new Date().toISOString(),
    };
    
    console.log(`✅ ${pageName}: Performance ${scores.performance.toFixed(0)}/100`);
    console.log(`   - FCP: ${(timing.firstContentfulPaint / 1000).toFixed(2)}s`);
    console.log(`   - LCP: ${(timing.largestContentfulPaint / 1000).toFixed(2)}s`);
    console.log(`   - TTI: ${(timing.timeToInteractive / 1000).toFixed(2)}s`);
    
  } catch (error) {
    console.error(`❌ Failed to benchmark ${pageName}:`, error.message);
    metrics.pages[pageName] = {
      url: pageUrl,
      error: error.message,
      timestamp: new Date().toISOString(),
    };
  }
}

/**
 * Analyze bundle size
 */
async function analyzeBundleSize() {
  console.log('\n📦 Analyzing bundle size...');
  
  try {
    const { stdout } = await execAsync('npm run build -- --report', { timeout: 120000 });
    
    // Parse build output
    const lines = stdout.split('\n');
    const bundleInfo = {
      dist: {},
      chunks: {},
      assets: {},
    };
    
    lines.forEach(line => {
      if (line.includes('dist')) {
        // Extract size information
        const match = line.match(/(\d+\.?\d*)\s*kb/i);
        if (match) {
          bundleInfo.total = parseFloat(match[1]);
        }
      }
    });
    
    metrics.bundleAnalysis = bundleInfo;
    console.log('✅ Bundle analysis complete');
    
  } catch (error) {
    console.error('❌ Failed to analyze bundle:', error.message);
  }
}

/**
 * Analyze component sizes and counts
 */
async function analyzeComponentMetrics() {
  console.log('\n🔍 Analyzing component metrics...');
  
  const srcDir = './src';
  const metrics_data = {
    componentCount: 0,
    totalLines: 0,
    largestComponents: [],
    hooksUsage: {},
    fileStats: {},
  };
  
  try {
    // Count components
    const { stdout: components } = await execAsync(`find ${srcDir}/components -name "*.tsx" | wc -l`);
    metrics_data.componentCount = parseInt(components);
    
    // Analyze file sizes
    const { stdout: filesInfo } = await execAsync(`find ${srcDir} -name "*.tsx" -exec wc -l {} + | sort -rn | head -20`);
    
    filesInfo.split('\n').forEach(line => {
      const parts = line.trim().split(/\s+/);
      if (parts.length >= 2 && !isNaN(parts[0])) {
        const lines = parseInt(parts[0]);
        const file = parts.slice(1).join(' ');
        if (file && !file.includes('total')) {
          metrics_data.largestComponents.push({ file, lines });
          metrics_data.totalLines += lines;
        }
      }
    });
    
    // Count hooks usage
    const { stdout: hooksCount } = await execAsync(`grep -r "useEffect\\|useQuery\\|useState\\|useMemo\\|useCallback" ${srcDir} --include="*.tsx" --include="*.ts" | wc -l`);
    metrics_data.hooksUsage.total = parseInt(hooksCount);
    
    metrics.componentMetrics = metrics_data;
    console.log('✅ Component analysis complete');
    console.log(`   - Total components: ${metrics_data.componentCount}`);
    console.log(`   - Total lines of code: ${metrics_data.totalLines}`);
    console.log(`   - Total hooks: ${metrics_data.hooksUsage.total}`);
    
  } catch (error) {
    console.error('❌ Failed to analyze components:', error.message);
  }
}

/**
 * Analyze API calls and network patterns
 */
async function analyzeNetworkPatterns() {
  console.log('\n🌐 Analyzing network patterns...');
  
  const networkMetrics = {
    apiEndpoints: [],
    requestPatterns: {},
    cacheStrategies: {},
  };
  
  try {
    // Count API endpoint patterns
    const { stdout: endpoints } = await execAsync('grep -r "axios\\|fetch\\|api\\.get\\|api\\.post" ./src --include="*.tsx" --include="*.ts" | grep -o "/[a-zA-Z]*" | sort | uniq -c | sort -rn');
    
    endpoints.split('\n').forEach(line => {
      const match = line.trim().match(/^(\d+)\s+(.+)$/);
      if (match) {
        networkMetrics.apiEndpoints.push({
          endpoint: match[2],
          frequency: parseInt(match[1]),
        });
      }
    });
    
    metrics.networkMetrics = networkMetrics;
    console.log('✅ Network analysis complete');
    console.log(`   - API endpoints: ${networkMetrics.apiEndpoints.length}`);
    
  } catch (error) {
    console.error('❌ Failed to analyze network patterns:', error.message);
  }
}

/**
 * Run all benchmarks
 */
async function runAllBenchmarks() {
  console.log('🚀 Starting comprehensive benchmarking...');
  console.log(`📍 Base URL: ${BASE_URL}`);
  console.log(`⏰ Timestamp: ${metrics.timestamp}`);
  
  // Check if dev server is running
  try {
    await execAsync('curl -s http://localhost:5173', { timeout: 5000 });
  } catch {
    console.error('❌ Dev server not running. Start it with: npm run dev');
    console.log('\nFalling back to static analysis only...');
    
    // Run static analysis only
    await analyzeComponentMetrics();
    await analyzeNetworkPatterns();
    
    // Save metrics
    saveMetrics();
    return;
  }
  
  // Run benchmarks for each page
  for (const page of PAGES) {
    await benchmarkPage(page.name, page.url);
    // Add delay between requests to avoid server overload
    await new Promise(resolve => setTimeout(resolve, 2000));
  }
  
  // Analyze components and network
  await analyzeComponentMetrics();
  await analyzeNetworkPatterns();
  await analyzeBundleSize();
  
  // Save results
  saveMetrics();
}

/**
 * Save metrics to file
 */
function saveMetrics() {
  const filename = `BENCHMARK_RESULTS_${new Date().toISOString().split('T')[0]}.json`;
  const filepath = path.join(process.cwd(), filename);
  
  fs.writeFileSync(filepath, JSON.stringify(metrics, null, 2));
  console.log(`\n✅ Benchmark results saved to: ${filename}`);
  
  // Also create a markdown report
  createMarkdownReport();
}

/**
 * Create a readable markdown report
 */
function createMarkdownReport() {
  let markdown = '# 📊 Performance Benchmark Report\n\n';
  markdown += `Generated: ${metrics.timestamp}\n\n`;
  
  markdown += '## 📈 Page Performance Scores\n\n';
  markdown += '| Page | Performance | Accessibility | Best Practices | SEO |\n';
  markdown += '|------|-------------|----------------|----------------|-----|\n';
  
  for (const [page, data] of Object.entries(metrics.pages)) {
    if (data.scores) {
      markdown += `| ${page} | ${data.scores.performance.toFixed(0)} | ${data.scores.accessibility.toFixed(0)} | ${data.scores.bestPractices.toFixed(0)} | ${data.scores.seo.toFixed(0)} |\n`;
    }
  }
  
  markdown += '\n## ⏱️ Core Web Vitals\n\n';
  markdown += '| Page | FCP | LCP | TTI | CLS |\n';
  markdown += '|------|-----|-----|-----|-----|\n';
  
  for (const [page, data] of Object.entries(metrics.pages)) {
    if (data.timing) {
      const fcp = (data.timing.firstContentfulPaint / 1000).toFixed(2);
      const lcp = (data.timing.largestContentfulPaint / 1000).toFixed(2);
      const tti = (data.timing.timeToInteractive / 1000).toFixed(2);
      const cls = (data.timing.cumulativeLayoutShift).toFixed(2);
      markdown += `| ${page} | ${fcp}s | ${lcp}s | ${tti}s | ${cls} |\n`;
    }
  }
  
  if (metrics.componentMetrics) {
    markdown += '\n## 🔍 Component Metrics\n\n';
    markdown += `- **Total Components**: ${metrics.componentMetrics.componentCount}\n`;
    markdown += `- **Total Lines of Code**: ${metrics.componentMetrics.totalLines}\n`;
    markdown += `- **Total Hooks**: ${metrics.componentMetrics.hooksUsage.total}\n`;
    
    markdown += '\n### Largest Components\n\n';
    markdown += '| Component | Lines |\n';
    markdown += '|-----------|-------|\n';
    metrics.componentMetrics.largestComponents.slice(0, 10).forEach(comp => {
      markdown += `| ${comp.file} | ${comp.lines} |\n`;
    });
  }
  
  const reportFile = `BENCHMARK_REPORT_${new Date().toISOString().split('T')[0]}.md`;
  fs.writeFileSync(path.join(process.cwd(), reportFile), markdown);
  console.log(`✅ Markdown report saved to: ${reportFile}`);
}

// Run benchmarks
runAllBenchmarks().catch(error => {
  console.error('Fatal error:', error);
  process.exit(1);
});
