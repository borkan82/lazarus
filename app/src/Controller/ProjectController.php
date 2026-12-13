<?php

declare(strict_types=1);

namespace App\Controller;

use App\Http\Csrf;
use App\Http\Request;
use App\Http\Response;
use App\Http\Router;
use App\Model\Project;
use App\Repository\CopybookRepository;
use App\Repository\ProgramRepository;
use App\Repository\ResultRepository;
use App\Service\CopybookService;
use App\Service\EngineUnavailable;
use App\Service\ExportService;
use App\Service\ProgramService;
use App\Service\ProjectService;
use App\Service\ValidationError;
use App\View;

final readonly class ProjectController
{
    public function __construct(
        private View $view,
        private Csrf $csrf,
        private ProjectService $projects,
        private ProgramRepository $programRepository,
        private ProgramService $programs,
        private CopybookRepository $copybookRepository,
        private CopybookService $copybooks,
        private ExportService $exports,
        private ResultRepository $results,
    ) {
    }

    /** @param array<string, string> $params */
    public function show(Request $request, array $params): Response
    {
        $project = $this->project($params);

        return $project === null ? Router::error($request, 404, 'No such project') : $this->page($project);
    }

    /** @param array<string, string> $params */
    public function upload(Request $request, array $params): Response
    {
        $project = $this->project($params);
        if ($project === null) {
            return Router::error($request, 404, 'No such project');
        }
        $name = $request->input('name') ?? '';
        try {
            $id = $this->programs->upload(
                $project->id,
                $request->files('source')[0] ?? null,
                $request->files('inputs'),
                $name,
            );
        } catch (ValidationError $error) {
            return $this->page($project, $error->getMessage(), $name, 422);
        }

        return Response::redirect("/programs/{$id}");
    }

    /** @param array<string, string> $params */
    public function uploadCopybooks(Request $request, array $params): Response
    {
        $project = $this->project($params);
        if ($project === null) {
            return Router::error($request, 404, 'No such project');
        }
        try {
            $this->copybooks->upload($project->id, $request->files('copybooks'));
        } catch (ValidationError $error) {
            return $this->page($project, status: 422, copybookError: $error->getMessage());
        }

        return Response::redirect("/projects/{$project->id}#copybooks");
    }

    /** @param array<string, string> $params */
    public function export(Request $request, array $params): Response
    {
        $project = $this->project($params);
        if ($project === null) {
            return Router::error($request, 404, 'No such project');
        }
        try {
            $export = $this->exports->export($project);
        } catch (EngineUnavailable $error) {
            return Router::error(
                $request,
                503,
                'The export needs the runtime files from the engine API: ' . $error->getMessage(),
            );
        }

        return new Response($export->bytes, 200, [
            'Content-Type' => 'application/zip',
            'Content-Disposition' => 'attachment; filename="' . $export->fileName . '"',
            'Cache-Control' => 'no-store',
        ]);
    }

    /** @param array<string, string> $params */
    private function project(array $params): ?Project
    {
        $id = Ids::from($params);

        return $id === null ? null : $this->projects->find($id);
    }

    private function page(
        Project $project,
        ?string $error = null,
        string $name = '',
        int $status = 200,
        ?string $copybookError = null,
    ): Response {
        return Response::html($this->view->render('project', [
            'title' => $project->name,
            'project' => $project,
            'programs' => $this->programRepository->forProject($project->id),
            'copybooks' => $this->copybookRepository->forProject($project->id),
            'statuses' => $this->results->latestStatuses($project->id),
            'csrf' => $this->csrf->token(),
            'error' => $error,
            'copybookError' => $copybookError,
            'name' => $name,
            'extensions' => ProgramService::EXTENSIONS,
            'copybookExtensions' => CopybookService::EXTENSIONS,
            'maxCases' => ProgramService::MAX_CASES,
            'maxCopybooks' => CopybookService::MAX_PER_PROJECT,
            'scripts' => ['upload.js'],
        ]), $status);
    }
}
