<?php

declare(strict_types=1);

namespace App\Controller;

use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use App\Repository\BenchmarkRepository;
use App\Service\BenchmarkReport;
use App\View;

/** The benchmark pages; the charts on them read GET /api/benchmarks/{id}. */
final readonly class BenchmarkController
{
    public function __construct(private View $view, private BenchmarkRepository $benchmarks)
    {
    }

    /** @param array<string, string> $params */
    public function index(Request $request, array $params): Response
    {
        return Response::html($this->view->render('benchmarks', [
            'title' => 'Benchmarks',
            'runs' => $this->benchmarks->all(),
            'section' => 'benchmarks',
        ]));
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        $run = $id === null ? null : $this->benchmarks->find($id);
        if ($run === null) {
            return Router::error($request, 404, 'No such benchmark');
        }

        return Response::html($this->view->render('benchmark', [
            'title' => "Benchmark {$run->key}",
            'report' => BenchmarkReport::build($run, $this->benchmarks->scores($run->id)),
            'scripts' => ['benchmark.js'],
            'wide' => true,
            'section' => 'benchmarks',
        ]));
    }

    /**
     * GET /api/benchmarks: every benchmark, newest first.
     *
     * @param array<string, string> $params
     */
    public function apiIndex(Request $request, array $params): Response
    {
        return Response::json(array_map(static fn ($run): array => $run->toArray(), $this->benchmarks->all()));
    }

    /**
     * GET /api/benchmarks/{id}: the benchmark with its summary per model and
     * mode and per sample and target.
     *
     * @param array<string, string> $params
     */
    public function apiShow(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        $run = $id === null ? null : $this->benchmarks->find($id);
        if ($run === null) {
            return Router::error($request, 404, 'No such benchmark');
        }

        return Response::json(BenchmarkReport::build($run, $this->benchmarks->scores($run->id))->toArray());
    }
}
