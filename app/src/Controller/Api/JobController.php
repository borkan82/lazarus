<?php

declare(strict_types=1);

namespace App\Controller\Api;

use App\Controller\Ids;
use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use App\Model\Job;
use App\Repository\JobRepository;
use App\Repository\ProgramRepository;
use App\Repository\ResultRepository;
use App\Service\JobService;
use App\Service\ValidationError;

/**
 * The JSON API. A POST needs the CSRF token in the X-CSRF-Token header;
 * the program page carries it in a <meta> tag.
 */
final readonly class JobController
{
    public function __construct(
        private ProgramRepository $programs,
        private JobRepository $jobs,
        private ResultRepository $results,
        private JobService $jobService,
    ) {
    }

    /**
     * GET /api/programs/{id}: the program with its latest results.
     *
     * @param array<string, string> $params
     */
    public function program(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        $program = $id === null ? null : $this->programs->find($id);
        if ($program === null) {
            return Router::error($request, 404, 'No such program');
        }
        $translations = [];
        foreach (Job::TARGETS as $target) {
            $translations[$target] = $this->results->latestTranslation($program->id, $target)?->toArray();
        }

        return Response::json([
            'id' => $program->id,
            'project_id' => $program->projectId,
            'name' => $program->name,
            'loc' => $program->loc,
            'test_cases' => $this->programs->caseNames($program->id),
            'explanation' => $this->results->latestExplanation($program->id)?->toArray($program->source),
            'translations' => $translations,
        ]);
    }

    /**
     * POST /api/programs/{id}/jobs with {"kind": "explain"} or
     * {"kind": "translate", "target": "python"|"php"}. 202 with the job; an
     * active job of the same kind and target is given back instead of a new one.
     *
     * @param array<string, string> $params
     */
    public function create(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        if ($id === null || $this->programs->find($id) === null) {
            return Router::error($request, 404, 'No such program');
        }
        try {
            $job = $this->jobService->queue($id, $request->input('kind') ?? '', $request->input('target'));
        } catch (ValidationError $error) {
            return Router::error($request, 422, $error->getMessage());
        }

        return Response::json($job->toArray(), 202)->withHeader('Location', "/api/jobs/{$job->id}");
    }

    /**
     * GET /api/programs/{id}/jobs: the latest 20, newest first.
     *
     * @param array<string, string> $params
     */
    public function forProgram(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        if ($id === null || $this->programs->find($id) === null) {
            return Router::error($request, 404, 'No such program');
        }

        return Response::json(array_map(static fn (Job $job): array => $job->toArray(), $this->jobs->forProgram($id)));
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        $job = $id === null ? null : $this->jobs->find($id);

        return $job === null ? Router::error($request, 404, 'No such job') : Response::json($job->toArray());
    }

    /** @param array<string, string> $params */
    public function translation(Request $request, array $params): Response
    {
        $id = Ids::from($params);
        $translation = $id === null ? null : $this->results->translation($id);

        return $translation === null
            ? Router::error($request, 404, 'No such translation')
            : Response::json($translation->toArray());
    }
}
