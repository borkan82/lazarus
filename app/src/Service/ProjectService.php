<?php

declare(strict_types=1);

namespace App\Service;

use App\Model\Project;
use App\Repository\DuplicateName;
use App\Repository\ProjectRepository;

final readonly class ProjectService
{
    public const MAX_NAME_LENGTH = 100;

    public function __construct(private ProjectRepository $projects)
    {
    }

    /** @return list<Project> */
    public function all(): array
    {
        return $this->projects->all();
    }

    public function find(int $id): ?Project
    {
        return $this->projects->find($id);
    }

    /** @throws ValidationError */
    public function create(string $name): Project
    {
        $name = trim(preg_replace('/\s+/u', ' ', $name) ?? '');
        if ($name === '') {
            throw new ValidationError('Give the project a name.');
        }
        if (mb_strlen($name) > self::MAX_NAME_LENGTH) {
            throw new ValidationError('A project name has at most ' . self::MAX_NAME_LENGTH . ' characters.');
        }
        try {
            return $this->projects->create($name);
        } catch (DuplicateName) {
            throw new ValidationError("A project named \"{$name}\" already exists.");
        }
    }
}
