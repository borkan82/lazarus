<?php

declare(strict_types=1);

namespace App;

use App\Controller\Api\JobController;
use App\Controller\Api\OllamaController;
use App\Controller\BenchmarkController;
use App\Controller\HealthController;
use App\Controller\HomeController;
use App\Controller\ProgramController;
use App\Controller\ProjectController;
use App\Http\Csrf;
use App\Http\Kernel;
use App\Http\Router;
use App\Http\Session;
use App\Repository\BenchmarkRepository;
use App\Repository\CopybookRepository;
use App\Repository\JobRepository;
use App\Repository\ProgramRepository;
use App\Repository\ProjectRepository;
use App\Repository\ResultRepository;
use App\Service\CopybookService;
use App\Service\EngineClient;
use App\Service\ExportService;
use App\Service\JobQueue;
use App\Service\JobService;
use App\Service\ProgramService;
use App\Service\ProjectService;
use Closure;

/**
 * Wires the application by hand (constructor injection, no container).
 * bootstrap.php passes the real session, engine client and queue; tests pass
 * fakes.
 */
final class Application
{
    /** @param (Closure(string): void)|null $log */
    public static function kernel(
        Database $db,
        Session $session,
        EngineClient $engine,
        JobQueue $queue,
        ?Closure $log = null,
    ): Kernel {
        $csrf = new Csrf($session);
        $view = new View(dirname(__DIR__) . '/templates');

        $projectRepository = new ProjectRepository($db);
        $programRepository = new ProgramRepository($db);
        $copybookRepository = new CopybookRepository($db);
        $jobRepository = new JobRepository($db);
        $resultRepository = new ResultRepository($db);

        $projects = new ProjectService($projectRepository);
        $programs = new ProgramService($programRepository, $copybookRepository, $engine);
        $copybooks = new CopybookService($copybookRepository);
        $jobs = new JobService($jobRepository, $queue, $log);

        $home = new HomeController($view, $csrf, $projects);
        $project = new ProjectController(
            $view,
            $csrf,
            $projects,
            $programRepository,
            $programs,
            $copybookRepository,
            $copybooks,
            new ExportService($programRepository, $copybookRepository, $resultRepository, $engine),
            $resultRepository,
        );
        $program = new ProgramController(
            $view,
            $csrf,
            $projects,
            $programRepository,
            $jobRepository,
            $resultRepository,
            $jobs,
        );
        $api = new JobController($programRepository, $jobRepository, $resultRepository, $jobs);
        $benchmarks = new BenchmarkController($view, new BenchmarkRepository($db));
        $health = new HealthController($db);

        $router = new Router();
        $router->get('/', $home->index(...));
        $router->post('/projects', $home->createProject(...));
        $router->get('/projects/{id}', $project->show(...));
        $router->post('/projects/{id}/programs', $project->upload(...));
        $router->post('/projects/{id}/copybooks', $project->uploadCopybooks(...));
        $router->get('/projects/{id}/export', $project->export(...));
        $router->get('/programs/{id}', $program->show(...));
        $router->post('/programs/{id}/jobs', $program->queueJob(...));
        $router->get('/benchmarks', $benchmarks->index(...));
        $router->get('/benchmarks/{id}', $benchmarks->show(...));

        $router->get('/api/programs/{id}', $api->program(...));
        $router->get('/api/programs/{id}/jobs', $api->forProgram(...));
        $router->post('/api/programs/{id}/jobs', $api->create(...));
        $router->get('/api/jobs/{id}', $api->show(...));
        $router->get('/api/translations/{id}', $api->translation(...));
        $router->get('/api/benchmarks', $benchmarks->apiIndex(...));
        $router->get('/api/benchmarks/{id}', $benchmarks->apiShow(...));
        $router->get('/api/ollama', (new OllamaController($engine))->show(...));

        $router->get('/health', $health->show(...));

        return new Kernel($router, $csrf, $log);
    }
}
