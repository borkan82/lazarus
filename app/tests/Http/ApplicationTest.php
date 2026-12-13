<?php

declare(strict_types=1);

namespace App\Tests\Http;

use App\Application;
use App\Http\ArraySession;
use App\Http\Csrf;
use App\Http\Kernel;
use App\Http\Request;
use App\Http\Response;
use App\Service\OllamaModels;
use App\Tests\Benchmarks;
use App\Tests\DatabaseTestCase;
use App\Tests\FakeEngine;
use App\Tests\FakeQueue;
use App\Tests\Uploads;

/** The whole app through the kernel: real routes, controllers, templates and database. */
final class ApplicationTest extends DatabaseTestCase
{
    private FakeQueue $queue;
    private Kernel $kernel;
    private string $token;
    private Uploads $uploads;

    protected function setUp(): void
    {
        parent::setUp();
        $session = new ArraySession();
        $this->queue = new FakeQueue();
        $this->kernel = Application::kernel($this->db, $session, new FakeEngine(), $this->queue, static function (): void {
        });
        $this->token = (new Csrf($session))->token();
        $this->uploads = new Uploads();
    }

    protected function tearDown(): void
    {
        $this->uploads->cleanup();
        parent::tearDown();
    }

    public function testUploadQueueAndPoll(): void
    {
        $this->post('/projects', ['name' => 'Demo']);
        $home = $this->get('/');
        self::assertMatchesRegularExpression('#<a href="/projects/(\d+)">Demo</a>#', $home->body);
        if (preg_match('#/projects/(\d+)#', $home->body, $match) !== 1) {
            self::fail('no project link');
        }
        $projectUrl = '/projects/' . $match[1];
        self::assertStringContainsString('enctype="multipart/form-data"', $this->get($projectUrl)->body);

        $upload = $this->kernel->handle(new Request('POST', $projectUrl . '/programs', body: ['_csrf' => $this->token], files: [
            'source' => [$this->uploads->file('hello.cbl', Uploads::HELLO)],
            'inputs' => [$this->uploads->file('01-basic.txt', "WORLD\n")],
        ]));
        self::assertSame(303, $upload->status);
        $programUrl = $upload->headers['Location'];
        self::assertMatchesRegularExpression('#^/programs/\d+$#', $programUrl);
        $programId = (int) substr($programUrl, strlen('/programs/'));

        $page = $this->get($programUrl);
        self::assertStringContainsString('<h1>HELLO</h1>', $page->body);
        self::assertStringContainsString('a &lt;b&gt;comment&lt;/b&gt; &amp; more', $page->body, 'the source is escaped');
        self::assertStringNotContainsString('<b>comment', $page->body);
        self::assertStringContainsString('data-poll="0"', $page->body);
        self::assertStringContainsString('<script src="/assets/js/program.js" defer>', $page->body);
        self::assertStringContainsString('Not translated yet.', $page->body);
        self::assertStringContainsString('(01-basic)', $page->body);
        self::assertStringContainsString('HELLO', $this->get($projectUrl)->body);

        $queued = $this->post($programUrl . '/jobs', ['task' => 'python']);
        self::assertSame(303, $queued->status);
        self::assertSame($programUrl . '#jobs', $queued->headers['Location']);
        self::assertCount(1, $this->queue->pushed);
        $page = $this->get($programUrl);
        self::assertStringContainsString('data-poll="1"', $page->body);
        self::assertStringContainsString('Translate to Python', $page->body);
        self::assertStringContainsString('status-queued', $page->body);

        $jobs = $this->json($this->get("/api/programs/{$programId}/jobs"));
        self::assertSame('queued', $jobs[0]['status']);
        self::assertSame('python', $jobs[0]['target']);
        $job = $this->json($this->get('/api/jobs/' . $jobs[0]['id']));
        self::assertSame($jobs[0], $job);

        $program = $this->json($this->get("/api/programs/{$programId}"));
        self::assertSame('HELLO', $program['name']);
        self::assertSame(['01-basic'], $program['test_cases']);
        self::assertNull($program['explanation']);
        self::assertSame(['python' => null, 'php' => null], $program['translations']);
    }

    public function testApiQueuesWithTheHeaderToken(): void
    {
        $programId = $this->program();
        $url = "/api/programs/{$programId}/jobs";

        self::assertSame(403, $this->kernel->handle(new Request('POST', $url, body: ['kind' => 'explain']))->status);
        $first = $this->apiPost($url, ['kind' => 'explain']);
        self::assertSame(202, $first->status);
        $job = $this->json($first);
        self::assertSame('/api/jobs/' . $job['id'], $first->headers['Location']);
        self::assertSame($job['id'], $this->json($this->apiPost($url, ['kind' => 'explain']))['id'], 'still queued');
        self::assertSame([$job['id']], $this->queue->pushed);

        $bad = $this->apiPost($url, ['kind' => 'translate', 'target' => 'cobol']);
        self::assertSame(422, $bad->status);
        self::assertArrayHasKey('error', $this->json($bad));
    }

    public function testUnknownThingsAre404(): void
    {
        $this->program();
        foreach (['/projects/999', '/projects/abc', '/programs/999', '/programs/0', '/api/programs/999',
            '/api/programs/999/jobs', '/api/jobs/1', '/api/translations/1'] as $path) {
            self::assertSame(404, $this->get($path)->status, $path);
        }
        self::assertSame(404, $this->post('/programs/999/jobs', ['task' => 'php'])->status);
        self::assertSame('{"error":"No such job"}', $this->get('/api/jobs/1')->body);
    }

    public function testARefusedUploadKeepsTheFormWithTheError(): void
    {
        $this->post('/projects', ['name' => 'Demo']);
        $projectId = (int) $this->scalar('SELECT id FROM project');
        $response = $this->kernel->handle(new Request('POST', "/projects/{$projectId}/programs", body: [
            '_csrf' => $this->token,
            'name' => '<my name>',
        ], files: ['source' => [$this->uploads->file('hello.cbl', Uploads::HELLO)]]));
        self::assertSame(422, $response->status);
        self::assertStringContainsString('Add at least one test input', $response->body);
        self::assertStringContainsString('value="&lt;my name&gt;"', $response->body);
    }

    public function testCopybooksAreUploadedAndListedOnTheProjectPage(): void
    {
        $this->post('/projects', ['name' => 'Demo']);
        $projectUrl = '/projects/' . (int) $this->scalar('SELECT id FROM project');

        $upload = $this->kernel->handle(new Request('POST', $projectUrl . '/copybooks', body: ['_csrf' => $this->token], files: [
            'copybooks' => [$this->uploads->file('CUST-REC.cpy', "       01  REC PIC X.\n")],
        ]));
        self::assertSame(303, $upload->status, $upload->body);
        self::assertSame($projectUrl . '#copybooks', $upload->headers['Location']);
        self::assertStringContainsString('<code>CUST-REC</code>', $this->get($projectUrl)->body);

        $again = $this->kernel->handle(new Request('POST', $projectUrl . '/copybooks', body: ['_csrf' => $this->token], files: [
            'copybooks' => [$this->uploads->file('cust-rec.cpy', "       01  REC PIC X.\n")],
        ]));
        self::assertSame(422, $again->status);
        self::assertStringContainsString('already has a copybook named cust-rec', $again->body);

        $noToken = $this->kernel->handle(new Request('POST', $projectUrl . '/copybooks', files: [
            'copybooks' => [$this->uploads->file('OTHER.cpy', "       01  O PIC X.\n")],
        ]));
        self::assertSame(403, $noToken->status);
        self::assertSame(404, $this->post('/projects/999/copybooks', [])->status);
    }

    public function testTheProjectExportIsAZipDownload(): void
    {
        $this->post('/projects', ['name' => 'Demo']);
        $id = (int) $this->scalar("SELECT id FROM project WHERE name = 'Demo'");
        self::assertStringNotContainsString("/projects/{$id}/export", $this->get("/projects/{$id}")->body, 'no programs, no link');
        $this->kernel->handle(new Request('POST', "/projects/{$id}/programs", body: ['_csrf' => $this->token], files: [
            'source' => [$this->uploads->file('hello.cbl', Uploads::HELLO)],
            'inputs' => [$this->uploads->file('01-basic.txt', "WORLD\n")],
        ]));
        self::assertStringContainsString("href=\"/projects/{$id}/export\"", $this->get("/projects/{$id}")->body);

        $export = $this->get("/projects/{$id}/export");
        self::assertSame(200, $export->status);
        self::assertSame('application/zip', $export->headers['Content-Type']);
        self::assertSame('attachment; filename="Demo.zip"', $export->headers['Content-Disposition']);
        self::assertStringStartsWith("PK\x03\x04", $export->body);
        self::assertSame(404, $this->get('/projects/999/export')->status);
    }

    public function testAnUnknownTaskIsShownOnTheProgramPage(): void
    {
        $response = $this->post('/programs/' . $this->program() . '/jobs', ['task' => 'rm -rf']);
        self::assertSame(422, $response->status);
        self::assertStringContainsString('Unknown task', $response->body);
        self::assertSame([], $this->queue->pushed);
    }

    public function testAnOversizedPostIsTooLargeNotACsrfError(): void
    {
        $response = $this->kernel->handle(new Request('POST', '/projects/1/programs', headers: [
            'Content-Type' => 'multipart/form-data; boundary=x',
            'Content-Length' => '5000000',
        ]));
        self::assertSame(413, $response->status);
    }

    private function program(): int
    {
        $this->post('/projects', ['name' => 'Demo']);
        $projectId = (int) $this->scalar('SELECT id FROM project');
        $upload = $this->kernel->handle(new Request('POST', "/projects/{$projectId}/programs", body: ['_csrf' => $this->token], files: [
            'source' => [$this->uploads->file('hello.cbl', Uploads::HELLO)],
            'inputs' => [$this->uploads->file('a.txt', "A\n")],
        ]));
        self::assertSame(303, $upload->status, $upload->body);

        return (int) substr($upload->headers['Location'], strlen('/programs/'));
    }

    public function testOllamaStatus(): void
    {
        $status = $this->get('/api/ollama');
        self::assertSame(200, $status->status);
        self::assertSame('no-store', $status->headers['Cache-Control'] ?? null);
        self::assertSame(
            ['state' => 'connected', 'model' => 'qwen2.5-coder:3b', 'models' => ['qwen2.5-coder:3b']],
            $this->json($status),
        );
        self::assertStringContainsString('id="ollama-status"', $this->get('/')->body, 'every page has the pill');
        self::assertStringContainsString('<script src="/assets/js/status.js" defer>', $this->get('/')->body);

        $missing = new FakeEngine(models: new OllamaModels(['llama3.2:3b'], 'qwen2.5-coder:3b'));
        self::assertSame('model-missing', $this->json($this->with($missing)->handle(new Request('GET', '/api/ollama')))['state']);
        $untagged = new FakeEngine(models: new OllamaModels(['mistral:latest'], 'mistral'));
        self::assertSame('connected', $this->json($this->with($untagged)->handle(new Request('GET', '/api/ollama')))['state']);

        $down = $this->with(new FakeEngine(down: true))->handle(new Request('GET', '/api/ollama'));
        self::assertSame(200, $down->status, 'a report, not an error');
        self::assertSame(
            ['state' => 'unavailable', 'error' => 'The engine API is not reachable (connection refused).'],
            $this->json($down),
        );
    }

    private function with(FakeEngine $engine): Kernel
    {
        return Application::kernel($this->db, new ArraySession(), $engine, new FakeQueue(), static function (): void {
        });
    }

    private function get(string $path): Response
    {
        return $this->kernel->handle(new Request('GET', $path));
    }

    public function testBenchmarkPagesAndApi(): void
    {
        self::assertStringContainsString('No benchmark loaded yet.', $this->get('/benchmarks')->body);
        self::assertSame(404, $this->get('/benchmarks/1')->status);
        self::assertSame(['error' => 'No such benchmark'], $this->json($this->get('/api/benchmarks/1')));

        $id = Benchmarks::insert($this->pdo, '20261212-first', [
            ['qwen<3b>', 'expressions', '01-payroll', 'python', 1, true, '100.00'],
            ['qwen<3b>', 'expressions', '01-payroll', 'php', 1, false, '15.00'],
        ], expected: 4);

        $list = $this->get('/benchmarks')->body;
        self::assertStringContainsString("<a href=\"/benchmarks/{$id}\">20261212-first</a>", $list);
        self::assertStringContainsString('qwen&lt;3b&gt;', $list, 'model names are escaped');
        self::assertStringContainsString('unfinished', $list);

        $page = $this->get("/benchmarks/{$id}")->body;
        self::assertStringContainsString('<h1>Benchmark 20261212-first</h1>', $page);
        self::assertStringContainsString('<script src="/assets/js/benchmark.js" defer>', $page);
        self::assertStringContainsString('<strong>57.5</strong>', $page);
        self::assertStringContainsString('2 of 4 translations ran', $page);
        self::assertStringContainsString('class="cell level-3"', $page);
        self::assertStringContainsString('class="cell level-0"', $page);
        self::assertStringNotContainsString('<3b>', $page);

        $all = $this->json($this->get('/api/benchmarks'));
        self::assertSame('20261212-first', $all[0]['key'] ?? null);
        $report = $this->json($this->get("/api/benchmarks/{$id}"));
        self::assertSame('unfinished', $report['run']['status'] ?? null);
        self::assertSame('57.5', $report['groups'][0]['mean_score'] ?? null);
        self::assertCount(2, $report['pairs'] ?? []);
    }

    /** @param array<string, string> $fields */
    private function post(string $path, array $fields): Response
    {
        return $this->kernel->handle(new Request('POST', $path, body: ['_csrf' => $this->token] + $fields));
    }

    /** @param array<string, string> $data */
    private function apiPost(string $path, array $data): Response
    {
        return $this->kernel->handle(new Request('POST', $path, body: $data, headers: [Csrf::HEADER => $this->token]));
    }

    /** @return array<mixed> */
    private function json(Response $response): array
    {
        self::assertSame('application/json', $response->headers['Content-Type'] ?? null);
        $data = json_decode($response->body, true);
        self::assertIsArray($data);

        return $data;
    }
}
