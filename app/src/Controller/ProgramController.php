<?php

declare(strict_types=1);

namespace App\Controller;

use App\Http\Csrf;
use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use App\Model\Job;
use App\Model\Program;
use App\Repository\JobRepository;
use App\Repository\ProgramRepository;
use App\Repository\ResultRepository;
use App\Service\JobService;
use App\Service\ProjectService;
use App\Service\ValidationError;
use App\View;

/** The program page: COBOL | explanation | Python | PHP, and the jobs that make them. */
final readonly class ProgramController
{
    public function __construct(
        private View $view,
        private Csrf $csrf,
        private ProjectService $projects,
        private ProgramRepository $programs,
        private JobRepository $jobs,
        private ResultRepository $results,
        private JobService $jobService,
    ) {
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        $program = $this->program($params);

        return $program === null ? Router::error($request, 404, 'No such program') : $this->page($program);
    }

    /** @param array<string, string> $params */
    public function queueJob(Request $request, array $params): Response
    {
        $program = $this->program($params);
        if ($program === null) {
            return Router::error($request, 404, 'No such program');
        }
        try {
            [$kind, $target] = JobService::task($request->input('task') ?? '');
            $this->jobService->queue($program->id, $kind, $target);
        } catch (ValidationError $error) {
            return $this->page($program, $error->getMessage(), 422);
        }

        return Response::redirect("/programs/{$program->id}#jobs");
    }

    /** @param array<string, string> $params */
    private function program(array $params): ?Program
    {
        $id = Ids::from($params);

        return $id === null ? null : $this->programs->find($id);
    }

    private function page(Program $program, ?string $error = null, int $status = 200): Response
    {
        $jobs = $this->jobs->forProgram($program->id);
        $translations = [];
        foreach (Job::TARGETS as $target) {
            $translations[$target] = $this->results->latestTranslation($program->id, $target);
        }

        return Response::html($this->view->render('program', [
            'title' => $program->name,
            'wide' => true,
            'scripts' => ['program.js'],
            'program' => $program,
            'project' => $this->projects->find($program->projectId),
            'caseNames' => $this->programs->caseNames($program->id),
            'jobs' => $jobs,
            'active' => array_values(array_filter($jobs, static fn (Job $job): bool => $job->active())),
            'explanation' => $this->results->latestExplanation($program->id),
            'translations' => $translations,
            'csrf' => $this->csrf->token(),
            'error' => $error,
        ]), $status);
    }
}
